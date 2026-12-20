// node tools/test-native-nutrition.cjs — real Page handlers, services/api.js and Flask.
const assert = require("node:assert/strict")
const { spawn } = require("node:child_process")
const { once } = require("node:events")
const { readFileSync } = require("node:fs")
const { resolve } = require("node:path")
const { createInterface } = require("node:readline")

const root = resolve(__dirname, "..")
const mini = resolve(root, "frontend/miniprogram")
const fixture = String.raw`
import logging, secrets, sys, threading
from werkzeug.serving import make_server
from app import create_app
from app.config import Config

class TestConfig(Config):
    APP_ENV = "testing"
    SECRET_KEY = secrets.token_hex()
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    UPLOAD_FOLDER = "./unused-native-test-uploads"
    AUTO_CREATE_TABLES = DOMAIN_REPOSITORIES_ENABLED = True
    AUTH_REQUIRED = HEALTH_CONSENT_REQUIRED = TOKEN_VERSION_REQUIRED = True
    SEED_DEMO = PERSIST_DEMO_STATE = False
    WECHAT_LOGIN_MODE = "mock"
    WECHAT_MOCK_OPENID = "native-nutrition-test"
    RATELIMIT_STORAGE_URI = "memory://"

logging.getLogger("werkzeug").setLevel(logging.ERROR)
with make_server("127.0.0.1", 0, create_app(TestConfig)) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(server.server_port, flush=True)
    sys.stdin.readline()
    server.shutdown()
`

const calls = []
const storage = new Map()
let lastToast, transportError
let inFlight = 0

function installWx(origin) {
  global.wx = {
    // The daily page imports ECharts, which detects WeChat via this API.
    getSystemInfoSync: () => ({ platform: "devtools", pixelRatio: 1 }),
    getAccountInfoSync: () => ({ miniProgram: { envVersion: "develop" } }),
    login: ({ success }) => success({ code: "native-test-code" }),
    getStorageSync: key => structuredClone(storage.get(key)),
    setStorageSync: (key, value) => storage.set(key, structuredClone(value)),
    removeStorageSync: key => storage.delete(key),
    pageScrollTo() {},
    showToast({ title }) { lastToast = title },
    showModal({ success }) { success({ confirm: true, cancel: false }) },
    async request({ url, method, header, data, timeout, success, fail }) {
      inFlight++
      try {
        const target = new URL(url)
        assert.equal(target.origin, origin, "请求只能发往本次测试的 Flask 端口")
        assert.ok(target.pathname.startsWith("/api/v1/"))
        if (method === "GET") {
          for (const [key, value] of Object.entries(data)) target.searchParams.append(key, value)
        }
        const response = await fetch(target, {
          method, headers: { "content-type": "application/json", ...header },
          body: method === "GET" ? undefined : JSON.stringify(data),
          redirect: "error", signal: AbortSignal.timeout(timeout)
        })
        const result = await response.json()
        const path = target.pathname.slice("/api/v1".length)
        calls.push({ method, path, query: target.searchParams, status: response.status,
          code: result.code, message: result.message,
          body: method === "GET" || path.startsWith("/auth/") ? null : structuredClone(data),
          data: path === "/auth/wechat-login" ? null : structuredClone(result.data) })
        success({ statusCode: response.status, data: result })
      } catch (err) {
        transportError = err
        fail(err)
      } finally { inFlight-- }
    }
  }
  require(resolve(mini, "config/index")).API_ORIGINS.develop = origin
}

function mount() {
  const name = "daily"
  const file = require.resolve(resolve(mini, "pages", name, "index.js"))
  let page
  global.Page = definition => { page = definition }
  delete require.cache[file]
  require(file)
  const wxml = readFileSync(resolve(mini, "pages", name, "index.wxml"), "utf8")
  for (const [, handler] of wxml.matchAll(/(?:bind|catch):?\w+="(\w+)"/g)) {
    assert.equal(typeof page[handler], "function", name + " 缺少事件处理函数 " + handler)
  }
  page.setData = function (patch, callback) {
    for (const [path, value] of Object.entries(patch)) {
      const keys = path.replace(/\[(\d+)\]/g, ".$1").split(".")
      const leaf = keys.pop()
      const parent = keys.reduce((obj, key) => obj[key], this.data)
      parent[leaf] = structuredClone(value)
    }
    callback?.()
  }
  return page
}

const event = (dataset = {}, value) => ({ currentTarget: { dataset }, detail: { value } })

function onlyCall(method, path, since = 0) {
  const matches = calls.slice(since).filter(c => c.method === method && c.path === path)
  assert.equal(matches.length, 1, `预期一次 ${method} ${path}，实际 ${matches.length}。页面提示 ${lastToast || "无"}`)
  const call = matches[0]
  assert.ok(call.status >= 200 && call.status < 300 && call.code === 0,
    `${method} ${path} HTTP ${call.status} / ${call.code} ${call.message}`)
  return call
}

const fields = ["calories", "carbs_g", "protein_g", "fiber_g", "fat", "sugar", "salt"]
const row = (page, i) => page.data.mealForm.foods[i]
const input = (page, i, field, value) =>
  page.editMealField(event({ uid: row(page, i).uid, field }, value))

// Wait for the actual debounce and the nested GET triggered by save/delete.
async function settle(page) {
  const deadline = Date.now() + 15000
  do {
    await new Promise(resolve => setTimeout(resolve, 15))
    if (transportError) throw transportError
    if (!inFlight && !page.data.savingMeal && !page.data.mealForm.foods.some(f => f.pending)) return
  } while (Date.now() < deadline)
  assert.fail(`页面未完成请求，最后提示 ${lastToast || "无"}`)
}

async function preview(page, i, action, expected) {
  const before = calls.length
  action()
  assert.equal(row(page, i).pending, true)
  assert.equal(row(page, i).result, null)
  await settle(page)
  const call = onlyCall("POST", "/nutrition/resolve", before)
  assert.deepEqual(call.body, expected)
  const { food, candidates } = call.data
  const draft = row(page, i)
  assert.equal(draft.error, "")
  assert.equal(food.name, expected.name)
  assert.equal(food.amount, expected.amount)
  assert.deepEqual(draft.result.options.map(o => o.id), candidates.map(c => c.food_id))
  const auto = {}
  for (const key of food.estimate.filled) {
    assert.ok(fields.includes(key) && Number.isFinite(food[key]) && food[key] >= 0)
    assert.equal(draft.manual[key], "", `${key} 不应转为手填`)
    auto[key] = String(food[key])
  }
  assert.deepEqual(draft.result.auto, auto)
  return food
}

function matched(food, grams) {
  const info = food.estimate
  assert.equal(info.status, "matched")
  assert.equal(info.grams, grams)
  assert.ok(info.source && info.label)
  assert.ok(food.calories > 0 && info.filled.includes("calories"))
}

function checkHistory(page, meal) {
  const { meals, nutrition, macros } = page.data.records
  assert.equal(meals.length, 1)
  const [item] = meals
  assert.equal(item.id, meal.id)
  assert.deepEqual([item.firstFood, ...item.otherFoods], meal.foods)
  assert.equal(item.history.length, 2)
  assert.ok(item.history.some(entry => entry.badge === "含估算"))
  assert.equal(item.totals.length, 7)
  const totals = [...nutrition, ...macros]
  assert.equal(totals.length, 7)
  assert.deepEqual(totals.map(t => t.value), item.totals.map(t => t.value))
  const keys = page.data.nutrients.map(n => n.key)
  assert.deepEqual([...keys].sort(), [...fields].sort())
  keys.forEach((key, index) => {
    const known = meal.foods.filter(food => Object.hasOwn(food, key))
    const sum = known.reduce((total, food) => total + food[key], 0)
    const value = sum > 0 && sum < 0.0001 ? "<0.0001" : Number(sum.toFixed(4))
    const unit = key === "calories" ? "kcal" : "g"
    const complete = known.length === meal.foods.length
    const expected = known.length ? `${complete ? "" : "已知小计 "}${value} ${unit}` : "待补"
    assert.equal(totals[index].value, expected, key)
    assert.equal(totals[index].complete, complete, key)
    assert.equal(totals[index].estimated, known.some(food => food.estimate.filled.includes(key)), key)
  })
}

async function openHistory(page, date, recordId) {
  const before = calls.length
  page.switchPanel(event({ panel: "diet" }))
  await page.loadDailyRecord(date)
  await settle(page)
  assert.equal(onlyCall("GET", "/daily-records", before).query.get("date"), date)
  assert.equal(page.data.activePanel, "diet")
  assert.equal(page.data.currentRecordId, recordId)
  assert.equal(page.data.selectedDate, date)
  assert.equal(page.data.mealStatus, "")
  return onlyCall("GET", `/daily-records/${recordId}/meals`, before).data.meals
}

async function writeMeal(page, foods, mealId) {
  const path = `/daily-records/${page.data.currentRecordId}/meals`
  const before = calls.length
  await page.saveMeal()
  await settle(page)
  const call = mealId ? onlyCall("PUT", `/meals/${mealId}`, before) : onlyCall("POST", path, before)
  assert.deepEqual(call.body, { meal_type: "lunch", meal_name: "午餐", foods })
  assert.equal(page.data.showMealForm, false, lastToast)
  const history = onlyCall("GET", path, before).data.meals
  assert.equal(history.length, 1)
  const [meal] = history
  assert.ok(meal.id)
  assert.equal(meal.id, mealId || call.data.id)
  assert.equal(meal.foods.length, foods.length)
  checkHistory(page, meal)
  return meal
}

async function nutrition(date, recordId) {
  let page = mount()
  try {
    assert.deepEqual(await openHistory(page, date, recordId), [])
    page.toggleMealForm()
    page.chooseMealType(event({}, "1"))
    const rice = { name: "米饭", amount: "" }
    const blank = await preview(page, 0, () => input(page, 0, "name", rice.name), rice)
    assert.equal(blank.estimate.status, "need_amount")
    assert.equal(blank.estimate.grams, null)
    assert.deepEqual(blank.estimate.filled, [])

    const base = await preview(page, 0, () => input(page, 0, "amount", "100g"), { ...rice, amount: "100g" })
    matched(base, 100)
    assert.equal(base.calories, 130)
    assert.ok(["exact", "alias"].includes(base.estimate.method))
    const larger = await preview(page, 0, () => input(page, 0, "amount", "150g"), { ...rice, amount: "150g" })
    matched(larger, 150)
    assert.equal(larger.calories, 195)
    assert.deepEqual([...larger.estimate.filled].sort(), [...base.estimate.filled].sort())
    for (const key of base.estimate.filled) {
      assert.ok(Math.abs(larger[key] - 1.5 * base[key]) <= 0.021, `${key} 未按份量缩放`)
    }
    input(page, 0, "calories", "0")
    assert.equal(row(page, 0).manual.calories, "0")
    console.log(`PASS 米饭空份量不估算，100g ${base.calories} kcal，150g ${larger.calories} kcal，手填覆盖为 0`)

    page.addFood()
    const fuzzy = { name: "米饭饭", amount: "100g" }
    const uncertain = await preview(page, 1, () => {
      input(page, 1, "name", fuzzy.name)
      input(page, 1, "amount", fuzzy.amount)
    }, fuzzy)
    assert.equal(uncertain.estimate.status, "ambiguous")
    assert.equal(uncertain.estimate.method, "fuzzy")
    assert.ok(!uncertain.food_id && !row(page, 1).foodId)
    assert.deepEqual(row(page, 1).result.auto, {})
    assert.ok(fields.every(key => !(key in uncertain)))
    const [choice] = row(page, 1).result.options
    assert.ok(choice?.id, "米饭饭没有第一条候选")
    assert.equal(choice.id, base.food_id, "第一条候选应为米饭")
    const second = { ...fuzzy, food_id: choice.id }
    const confirmed = await preview(page, 1, () => {
      page.selectFood(event({ uid: row(page, 1).uid, id: choice.id }))
    }, second)
    matched(confirmed, 100)
    assert.equal(confirmed.estimate.method, "selected")
    assert.equal(confirmed.food_id, choice.id)
    assert.equal(confirmed.calories, base.calories)
    console.log("PASS 米饭饭未选时无估算，点选米饭携带候选 ID 重新计算")

    const first = { name: "米饭", amount: "150g", calories: 0 }
    const saved = await writeMeal(page, [first, second])
    const [zero, selected] = saved.foods
    assert.equal(zero.calories, 0)
    assert.equal(zero.amount, first.amount)
    assert.equal(zero.name, first.name)
    assert.ok(!zero.estimate.filled.includes("calories"))
    assert.equal(zero.estimate.grams, 150)
    assert.equal(zero.carbs_g, larger.carbs_g)
    assert.ok(zero.estimate.filled.includes("carbs_g"))
    assert.deepEqual(selected, confirmed)
    console.log("PASS 整餐 POST 仅提交手填值和已确认 ID，刷新后两项食物、手填 0 和七项汇总一致")

    page.editMeal(event({ id: saved.id }))
    assert.equal(row(page, 0).manual.calories, "0")
    assert.equal(row(page, 0).manual.carbs_g, "")
    assert.equal(row(page, 0).result.auto.carbs_g, String(zero.carbs_g))
    assert.equal(row(page, 1).foodId, choice.id)
    const changed = { ...second, amount: "150g" }
    const updated = await preview(page, 1, () => input(page, 1, "amount", "150g"), changed)
    matched(updated, 150)
    assert.equal(updated.calories, 195)
    const preserved = { ...first }
    if (zero.food_id) preserved.food_id = zero.food_id
    const edited = await writeMeal(page, [preserved, changed], saved.id)
    assert.equal(edited.foods[0].calories, 0)
    assert.ok(!edited.foods[0].estimate.filled.includes("calories"))
    assert.equal(edited.foods[0].carbs_g, zero.carbs_g)
    assert.deepEqual(edited.foods[1], updated)
    console.log("PASS PUT 修改第二项份量，保留第一项手填 0，自动项由后端重算")

    page.onUnload()
    page = mount()
    assert.deepEqual(await openHistory(page, date, recordId), [edited])
    checkHistory(page, edited)
    const before = calls.length
    page.deleteMeal(event({ id: edited.id }))
    await settle(page)
    onlyCall("DELETE", `/meals/${edited.id}`, before)
    assert.deepEqual(onlyCall("GET", `/daily-records/${recordId}/meals`, before).data.meals, [])
    const { meals, nutrition, macros } = page.data.records
    assert.deepEqual(meals, [])
    assert.equal(nutrition.length + macros.length, 7)
    assert.ok([...nutrition, ...macros].every(n => n.value === "待补" && !n.complete))
    assert.deepEqual(await openHistory(page, date, recordId), [])
    console.log("PASS 重新挂载原生页面按历史日期查询，删除后列表为空、七项待补，复查无残留")
  } finally { page.onUnload() }
}

// Second WeChat client shares only the mock OpenID, never this page's storage or API state.
async function withdrawal(api, origin) {
  const remote = async (path, body, token) => {
    const response = await fetch(origin + "/api/v1" + path, {
      method: "POST", redirect: "error", signal: AbortSignal.timeout(12000),
      headers: { "Content-Type": "application/json", ...(token ? { Authorization: "Bearer " + token } : {}) },
      body: JSON.stringify(body)
    })
    const result = await response.json()
    assert.equal(result.code, 0, result.message)
    return result.data
  }
  const { token } = await remote("/auth/wechat-login", { code: "second-device" })
  const revoke = () => remote("/me/consents/withdraw", { confirmation: "撤回授权" }, token)
  const launches = []
  wx.reLaunch = ({ url }) => launches.push(url)
  let page = mount()
  const original = wx.request
  try {
    page.onLoad()
    await page.onShow()
    await settle(page)
    assert.equal(page.data.consentState, "ready")
    page.switchPanel(event({ panel: "diet" }))
    page.toggleMealForm()
    input(page, 0, "name", "米饭")
    input(page, 0, "amount", "100g")
    await page.saveMeal()
    await settle(page)
    assert.equal(page.data.records.meals.length, 1)
    page.toggleMealForm()
    input(page, 0, "name", "米饭饭")
    await settle(page)
    assert.ok(row(page, 0).result.options.length)
    page.addFood()
    input(page, 1, "name", "米饭")
    input(page, 1, "amount", "100g")
    input(page, 1, "calories", "0")
    await settle(page)
    const draft = structuredClone(page.data.mealForm)
    page.onHide()
    assert.equal(page.data.consentState, "checking")
    const start = calls.length
    await page.onShow()
    assert.equal(calls[start].path, "/me/consents")
    assert.deepEqual(page.data.mealForm, draft)
    assert.equal(page.data.consentState, "ready")

    // Hold back an actual successful HTTP response until after a different request gets 40303.
    const held = new Promise((resolve, reject) => {
      wx.request = opts => {
        if (!opts.url.endsWith("/nutrition/resolve")) return original(opts)
        wx.request = original
        return original({ ...opts, fail: reject, success(response) {
          if (response.data.code !== 0) return reject(new Error(response.data.message))
          resolve(() => opts.success(response))
        } })
      }
    })
    input(page, 1, "amount", "150g")
    const release = await held
    await revoke()
    const lostAt = calls.length
    page.selectFood(event({ uid: row(page, 0).uid, id: row(page, 0).result.options[0].id }))
    await settle(page)
    const denied = calls[lostAt]
    assert.equal(denied.path, "/nutrition/resolve")
    assert.equal(denied.status, 403)
    assert.equal(denied.code, 40303)
    assert.deepEqual(launches, ["/pages/consent/index"])
    assert.equal(page.data.consentState, "revoked")
    assert.equal(page.data.showMealForm, false)
    assert.equal(page.data.currentRecordId, null)
    assert.deepEqual(page.data.records.meals, [])
    assert.deepEqual(page.data.mealForm.foods, [])
    assert.deepEqual(page.data.records.nutrition, [])
    assert.deepEqual(page.data.records.macros, [])
    assert.deepEqual(Object.keys(page.foodTasks), [])
    await release()
    await settle(page)
    assert.ok(!JSON.stringify(page.data).includes("米饭"))
    assert.equal(launches.length, 1)
    page.onUnload()

    const accepted = await api.acceptConsents({
      privacy_policy_accepted: true, user_agreement_accepted: true, health_data_consent: true
    })
    assert.equal(accepted.code, 0)
    page = mount()
    page.onLoad()
    await page.onShow()
    await settle(page)
    assert.equal(page.data.records.meals.length, 1)
    page.onHide()
    await revoke()
    const before = calls.length
    await page.onShow()
    await settle(page)
    assert.deepEqual(calls.slice(before).map(c => c.path), ["/me/consents"])
    assert.deepEqual(page.data.records.meals, [])
    assert.equal(page.data.consentState, "revoked")
    assert.deepEqual(launches, ["/pages/consent/index", "/pages/consent/index"])
    console.log("PASS 跨会话撤权，40303 清除敏感视图，旧预览失效，返回前台先核验，有效时保留草稿")
    return denied
  } finally {
    wx.request = original
    page.onUnload()
  }
}

async function run() {
  const server = spawn(resolve(root, ".venv/Scripts/python.exe"), ["-B", "-X", "utf8", "-c", fixture], {
    cwd: resolve(root, "backend"), windowsHide: true, stdio: ["pipe", "pipe", "inherit"]
  })
  const closed = once(server, "close")
  const lines = createInterface({ input: server.stdout })
  const deadline = setTimeout(() => server.kill(), 60000).unref()
  try {
    const [port] = await Promise.race([
      once(lines, "line"),
      closed.then(([code]) => { throw Error("Flask 启动失败，退出码 " + code) })
    ])
    assert.match(port, /^[1-9]\d{0,4}$/)
    const origin = "http://127.0.0.1:" + port
    installWx(origin)
    const api = require(resolve(mini, "services/api"))
    const consent = await api.acceptConsents({
      privacy_policy_accepted: true, user_agreement_accepted: true, health_data_consent: true
    })
    assert.equal(consent.code, 0, consent.message)
    onlyCall("POST", "/auth/wechat-login")
    onlyCall("PUT", "/me/consents")
    // A past Beijing date also tests date propagation without a midnight race.
    const date = new Date(Date.now() + 8 * 3600000 - 86400000).toISOString().slice(0, 10)
    const created = await api.createDailyRecord(date)
    assert.equal(created.code, 0, created.message)
    await nutrition(date, created.data.record.id)
    const denied = await withdrawal(api, origin)
    for (const call of calls) {
      if (call === denied) continue
      assert.ok(call.status >= 200 && call.status < 300 && call.code === 0, call.message)
      assert.equal(typeof call.message, "string")
    }
    console.log(`PASS 原生端 ${calls.length} 次 HTTP 请求，含 1 次预期的 40303，第二会话独立撤权`)
  } finally {
    server.stdin.end()
    const [code] = await closed
    clearTimeout(deadline)
    assert.equal(code, 0, "Flask 异常退出")
  }
}

run().catch(error => {
  for (const c of calls) console.error(c.method, c.path, c.status, c.code, c.message)
  console.error(error)
  process.exitCode = 1
})
