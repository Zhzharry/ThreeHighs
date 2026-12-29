// node tools/test-native-flow.cjs — real Page handlers, services/api.js and Flask.
const assert = require("node:assert/strict")
const { spawn } = require("node:child_process")
const { once } = require("node:events")
const { readFileSync } = require("node:fs")
const { resolve } = require("node:path")
const { createInterface } = require("node:readline")

const root = resolve(__dirname, "..")
const mini = resolve(root, "frontend/miniprogram")
// Explicit opt-in only. The online test sends one synthetic public food question.
const cloudAI = process.argv.includes("--cloud-ai")
const mockAI = process.argv.includes("--mock-ai")
assert.ok(!(cloudAI && mockAI), "请选择一种测试模式")
const fixture = String.raw`
import logging, secrets, sys, threading, tempfile, json, os
uploads = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
from werkzeug.serving import make_server
from app import create_app
from app.config import Config

class TestConfig(Config):
    APP_ENV = "testing"
    SECRET_KEY = secrets.token_hex()
    SQLALCHEMY_DATABASE_URI = "sqlite:///" + uploads.name.replace(chr(92),"/") + "/test.sqlite"
    UPLOAD_FOLDER = uploads.name
    AUTO_CREATE_TABLES = DOMAIN_REPOSITORIES_ENABLED = True
    AUTH_REQUIRED = HEALTH_CONSENT_REQUIRED = TOKEN_VERSION_REQUIRED = True
    SEED_DEMO = PERSIST_DEMO_STATE = False
    WECHAT_LOGIN_MODE = "mock"
    WECHAT_MOCK_OPENID = "native-flow-test"
    RATELIMIT_STORAGE_URI = "memory://"

if os.getenv("TEST_CHAT_STUB") == "flow":
    import app.services.coach as coach
    TestConfig.DEEPSEEK_API_KEY = "stub"
    def answer(q, context, history=()):
        excerpts = [item["内容"] for item in context["本地搜索结果"]]
        return "模拟回复 " + " ".join(excerpts), "ok", 54
    coach.cloud = answer
if os.getenv("TEST_CHAT_STUB") == "1":
    import app.services.coach as coach
    TestConfig.DEEPSEEK_API_KEY = "stub"
    class MockConnection:
        count = 0
        status = 200

        def __init__(self, host, **kwargs):
            assert host == "api.deepseek.com"

        def request(self, method, path, body, headers):
            MockConnection.count += 1
            assert MockConnection.count <= 2
            assert (method, path) == ("POST", "/chat/completions")
            prompt = json.loads(json.loads(body)["messages"][-1]["content"])
            if MockConnection.count == 1:
                assert prompt["问题"] == "150克米饭热量"
                assert "195" in prompt["本地搜索结果"][0]["内容"]
                assert set(prompt["本地搜索结果"][0]) == {"来源","内容"}
                assert "最近对话" not in prompt
            else:
                assert prompt["问题"] == "我会生病嘛？"
                assert prompt["最近对话"] == [{"问题":"150克米饭热量","回答":"估算为 195 kcal。"}]
                assert prompt["本地搜索结果"] == []
                assert prompt["允许使用个人记录"] is False

        def getresponse(self):
            return self

        def read(self, size):
            return json.dumps({"usage":{"total_tokens":54},"choices":[
                {"message":{"content":"估算为 195 kcal。" if MockConnection.count == 1 else "你最近有什么担心的事吗？"},"finish_reason":"stop"}
            ]}).encode()

        def close(self):
            pass

    coach.HTTPSConnection = MockConnection

logging.getLogger("werkzeug").setLevel(logging.ERROR)
with make_server("127.0.0.1", 0, create_app(TestConfig), threaded=True) as server:
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(server.server_port, flush=True)
    sys.stdin.buffer.read(1)
    server.shutdown()
uploads.cleanup()
`

const calls = []
const storage = new Map()
let destination, lastToast

function installWx(origin) {
  global.wx = {
    getSystemInfoSync: () => ({ platform: "devtools", pixelRatio: 1 }),
    getAccountInfoSync: () => ({ miniProgram: { envVersion: "develop" } }),
    login: ({ success }) => success({ code: "native-test-code" }),
    getStorageSync: key => structuredClone(storage.get(key)),
    setStorageSync: (key, value) => storage.set(key, structuredClone(value)),
    removeStorageSync: key => storage.delete(key),
    pageScrollTo() {},
    showToast({ title }) { lastToast = title },
    showModal({ success }) { success({ confirm: true, cancel: false }) },
    navigateTo({ url }) { destination = url },
    async uploadFile({ url, filePath, name, formData, header, timeout, success, fail }) {
      try {
        const target = new URL(url)
        assert.equal(target.origin, origin)
        assert.equal(target.pathname, "/api/v1/reports/upload")
        const data = new FormData()
        for (const [key,value] of Object.entries(formData)) data.set(key, value)
        data.set(name, new Blob([readFileSync(filePath)]), require("node:path").basename(filePath))
        const response = await fetch(target, {method:"POST", headers:header, body:data,
          redirect:"error", signal:AbortSignal.timeout(timeout)})
        const text = await response.text()
        calls.push({method:"POST", path:"/reports/upload", status:response.status, ...JSON.parse(text)})
        success({statusCode:response.status, data:text})
      } catch (err) { fail(err) }
    },
    async request({ url, method, header, data, timeout, success, fail }) {
      try {
        const target = new URL(url)
        assert.equal(target.origin, origin, "请求只能发往本次测试的 Flask 端口")
        if (method === "POST" && target.pathname.endsWith("/messages") && (cloudAI || mockAI)) {
          assert.equal(data.cloud_consent, true)
          assert.equal(data.use_daily_context, false)
          assert.ok(data.content === "150克米饭热量" || (mockAI && data.content === "我会生病嘛？"))
        }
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
          data: path === "/auth/wechat-login" ? null : structuredClone(result.data) })
        success({ statusCode: response.status, data: result })
      } catch (err) { fail(err) }
    }
  }
  require(resolve(mini, "config/index")).API_ORIGINS.develop = origin
}

function mount(name) {
  const file = require.resolve(resolve(mini, "pages", name, "index.js"))
  let page
  global.Page = definition => { page = definition }
  delete require.cache[file]
  require(file)
  const wxml = readFileSync(resolve(mini, "pages", name, "index.wxml"), "utf8")
  for (const [, handler] of wxml.matchAll(/(?:bind|catch):?\w+="(\w+)"/g)) {
    assert.equal(typeof page[handler], "function", name + " 缺少事件处理函数 " + handler)
  }
  page.setData = function (patch) {
    for (const [path, value] of Object.entries(patch)) {
      const keys = path.replace(/\[(\d+)\]/g, ".$1").split(".")
      const leaf = keys.pop()
      const parent = keys.reduce((obj, key) => obj[key], this.data)
      parent[leaf] = structuredClone(value)
    }
  }
  return page
}

const event = (dataset = {}, value) => ({ currentTarget: { dataset }, detail: { value } })

function onlyCall(method, path, since = 0) {
  const matches = calls.slice(since).filter(c => c.method === method && c.path === path)
  assert.equal(matches.length, 1, `预期一次 ${method} ${path}，实际 ${matches.length}。页面提示 ${lastToast || "无"}`)
  return matches[0]
}

function checkWorkout(row, date) {
  assert.ok(row.id)
  assert.equal(row.date, date)
  assert.equal(row.sets_count, 4)
  assert.equal(row.volume_kg, 2560)
  assert.equal(row.exercises.length, 1)
  const [exercise] = row.exercises
  assert.equal(exercise.name, "高位下拉")
  assert.equal(exercise.mode, "per_side")
  assert.equal(exercise.sets.length, 4)
  for (const set of exercise.sets) {
    assert.equal(set.weight_kg, 40)
    assert.equal(set.reps, 8)
  }
}

async function training(date) {
  const page = mount("fitness")
  try {
    page.onLoad({ date })
    await page.onShow()
    assert.equal(page.data.error, "")
    assert.deepEqual(page.data.overview.training_dates, [])
    await page.switchTab(event({ i: 2 }))
    assert.equal(page.data.tab, 2)
    assert.equal(page.data.searchError, "")
    assert.equal(page.data.summary.count, 0)
    assert.equal(page.data.filterOpen, false)
    await page.selectHistoryRange(event({ days: 7 }))
    assert.equal(page.data.historyDays, 7)
    assert.equal(page.data.total, 0)
    await page.switchTab(event({ i: 0 }))
    page.start(event())
    page.editInput(event({ key: "weight_kg" }, "72"))
    page.editInput(event({ key: "duration_min" }, "35"))
    page.openLibrary()
    const i = page.data.choices.findIndex(ex => ex.name === "高位下拉" && ex.mode === "per_side")
    assert.ok(i >= 0, "动作库缺少双侧高位下拉")
    page.closeLibrary()
    const quick = page.data.quickMoves.findIndex(ex => ex.name === "高位下拉")
    assert.ok(quick >= 0)
    page.addExercise(event({quick}))
    page.editInput(event({ i: 0, j: 0, key: "weight_kg" }, "40"))
    page.editInput(event({ i: 0, j: 0, key: "reps" }, "8"))
    await page.exerciseAction(event({ i: 0, action:"addThree" }))
    assert.deepEqual(page.data.stats, { kg:0, count:0, pending:4 })
    for (let j = 0; j < 4; j++) {
      await page.exerciseAction(event({ i: 0, j, action: "done" }))
    }
    await page.exerciseAction(event({ i:0, action:"add" })) // Leave the fifth set unchecked.
    assert.deepEqual(page.data.stats, { kg: 2560, count: 4, pending: 1 })
    await page.saveEdit()
    assert.equal(page.data.error, "")
    assert.equal(page.data.draft, null, lastToast)
    assert.deepEqual(page.data.overview.training_dates, [date])
    const saved = onlyCall("POST", "/fitness/workouts").data
    checkWorkout(saved, date)
    await page.switchTab(event({ i: 2 }))
    page.toggleFilter()
    page.input(event({ key: "filter.exercise" }, "高位下拉"))
    await page.search()
    assert.equal(page.data.summary.volume_kg, 2560)
    assert.equal(page.data.history[0].id, saved.id)
    await page.clearFilter()
    assert.equal(page.data.historyDays, 30)
    assert.equal(page.data.total, 1)
    console.log("PASS 运动历史空列表、7 天范围、记录后动作查询和 30 天重置")
    await page.switchTab(event({ i: 0 }))

    const before = calls.length
    await page.dayHistory()
    assert.equal(page.data.searchError, "")
    const history = onlyCall("GET", "/fitness/workouts", before)
    assert.equal(history.query.has("exercise"), false)
    assert.equal(history.query.get("start_date"), date)
    assert.equal(history.query.get("end_date"), date)
    assert.deepEqual(history.data.items, [saved])
    assert.equal(page.data.history.length, 1)
    page.expand(event({ i: 0 }))
    assert.equal(page.data.expanded, 0)
    assert.equal(page.data.history[0].id, saved.id)
    checkWorkout({ ...page.data.history[0], exercises: page.data.detail }, date)
    assert.equal(page.data.summary.volume_kg, 2560)
    assert.equal(page.data.summary.sets_count, 4)
    assert.equal(page.data.summary.count, 1)
    console.log("PASS 高位下拉 40 kg × 双侧 × 8 次 × 4 组 = 2560 kg，未完成组已排除")
    page.switchTab(event({ i: 0 }))
    page.monitor()
    assert.equal(destination, "/pages/monitoring/index?date=" + date)
  } finally { page.onUnload() }
}

async function lipids(date) {
  const options = Object.fromEntries(new URLSearchParams(destination.split("?")[1]))
  const values = { tc: 4.56, tg: 1.12, ldl: 2.123, hdl: 1.35 }
  const page = mount("monitoring")
  await page.onLoad(options)
  assert.equal(page.data.error, "")
  assert.equal(page.data.count, 0)
  page.openForm(event())
  page.editField(event({ key: "context", scene: "lab" }))
  page.editField(event({ key: "time" }, "08:40"))
  for (const [key, value] of Object.entries(values)) page.editField(event({ key }, String(value)))
  const before = calls.length
  await page.save()
  assert.equal(page.data.formError, "")
  assert.equal(page.data.error, "")
  assert.equal(page.data.form, null)
  const saved = onlyCall("POST", "/monitoring").data
  assert.ok(saved.id)
  assert.equal(onlyCall("GET", "/monitoring", before).data.entries[0].id, saved.id)
  assert.equal(page.data.count, 1)
  page.onUnload()

  const fresh = mount("monitoring")
  const reload = calls.length
  await fresh.onLoad(options)
  assert.equal(fresh.data.error, "")
  const [entry] = onlyCall("GET", "/monitoring", reload).data.entries
  assert.equal(entry.id, saved.id)
  assert.equal(entry.source, "manual")
  assert.equal(entry.context, "lab")
  assert.equal(entry.date, date)
  assert.equal(entry.time, "08:40")
  assert.equal(fresh.data.history.length, 1)
  const { readings, editable } = fresh.data.history[0]
  assert.equal(editable, true)
  assert.deepEqual(readings.map(r => r.label), ["TC", "TG", "LDL-C", "HDL-C"])
  assert.deepEqual(readings.map(r => r.value), Object.values(values))
  for (const [key, value] of Object.entries(values)) {
    assert.equal(entry[key], value)
    fresh.changeMetric(event({ key }))
    assert.equal(fresh.data.chart.selected.latest, value)
    assert.equal(fresh.data.metric.unit, "mmol/L")
  }
  fresh.onUnload()
  console.log("PASS 化验血脂 TC、TG、LDL-C、HDL-C，保存刷新及重新打开后的历史与趋势")
}

async function reports(date, api) {
  const page = mount("daily")
  try {
    for (const name of ["report.png", "scanned.pdf", "mixed.pdf"]) {
      const file = resolve(root,"output/demo/v13",name)
      page.data.selectedDate=date
      await page.handleReportImage({tempFilePath:file,size:readFileSync(file).length},
        name.endsWith(".pdf")?"聊天文件":"拍照",name.endsWith(".pdf")?"PDF":"图片")
      const id = page.data.records.selectedReport.reportId
      assert.ok(id,page.data.records.selectedReport.preview)
      await page.startRecognition()
      await page.loadReportDetail(id)
      const shown = page.data.records
      assert.equal(shown.selectedReport.state,"review_pending",shown.selectedReport.preview)
      assert.deepEqual(shown.reports.slice(-3).map(i => i.value),["7.32","4.31","1.28"])
      assert.equal(shown.reports.at(-3).status,"high")
      assert.ok(shown.extractionNotes.length)
      if (name==="report.png") {
        page.toggleReportEdit()
        page.changeReportStatus(event({index:0},"2"))
        assert.equal(shown.reports[0].status,"high")
        await page.saveReportCorrections()
        await page.loadReportDetail(id)
      }
      await page.confirmCurrentReport()
      assert.equal(page.data.records.selectedReport.state,"completed")
      const chat=(await api.createAiConversation({title:"核对报告",source:"manual",related_date:date})).data
      const answer=(await api.sendAiMessage(chat.conversation_id,{content:"我的报告异常",related_date:date,
        cloud_consent:true,use_daily_context:true,retrieval_mode:"relevant"})).data
      assert.equal(answer.retrieval.mode,"deepseek")
      assert.equal(answer.retrieval.items[0].source_id,String(id))
      assert.match(answer.assistant_message.content,/7[.]32/)
      assert.equal((await api.deleteReport(id)).code,0)
      console.log("PASS 小程序上传、OCR、页面回填、确认与删除",name)
    }
  } finally { page.onUnload() }
}

async function chat() {
  const page = mount("ai")
  await page.loadConversations()
  assert.equal(page.data.historyHint, "暂无对话")
  assert.equal(page.data.cloudReady, true, "检查测试后端的 DeepSeek 配置")
  page.createNewConversation()
  page.setPrivate(event({}, false))
  const question = "150克米饭热量"
  page.editDraftText(event({}, question))
  await page.sendCurrentQuestion()
  assert.equal(page.data.cloudReady, true)
  assert.equal(page.data.isSending, false)
  assert.equal(page.data.messages.length, 2, lastToast)
  const id = page.data.currentConversationId
  const path = "/ai/conversations/" + id + "/messages"
  const reply = onlyCall("POST", path).data
  const message = page.data.messages[1]
  assert.match(message.text, /195/)
  {
    if (mockAI) assert.equal(reply.total_tokens, 54)
    assert.equal(reply.provider_status, "ok")
    assert.equal(message.modeLabel, "DeepSeek · AI 生成")
    assert.ok(reply.total_tokens > 0)
    assert.doesNotMatch(message.text, /Tokens/i)
    assert.match(message.evidence, /195/)
    assert.equal(message.text,reply.assistant_message.content)
    assert.doesNotMatch(message.text,/原始依据|DeepSeek 解读/)
    if (mockAI) {
      await page.sendQuestion("我会生病嘛？")
      assert.match(page.data.messages.at(-1).text,/担心/)
      assert.equal(page.data.messages.at(-1).modeLabel,"DeepSeek · AI 生成")
      assert.equal(page.data.messages.at(-1).evidence,"")
    }
  }
  if (!cloudAI && !mockAI) {
    const since = calls.length
    await page.chooseQuestion(event({question}))
    assert.equal(onlyCall("POST", path, since).data.provider_status, "ok")
    assert.equal(page.data.messages.at(-1).modeLabel, "DeepSeek · AI 生成")
  }
  const fresh = mount("ai")
  await fresh.loadConversations()
  assert.equal(fresh.data.chatRecords[0].id, id)
  await fresh.openConversation(id)
  assert.deepEqual(fresh.data.messages.map(m => m.text), page.data.messages.map(m => m.text))
  assert.deepEqual(fresh.data.messages.map(m => m.modeLabel), page.data.messages.map(m => m.modeLabel))
  assert.deepEqual(fresh.data.messages.map(m => m.evidence), page.data.messages.map(m => m.evidence))
  console.log("PASS 小程序 AI 输入、195 kcal、授权状态、强制模型回复、重开会话回读")
}

async function run() {
  const server = spawn(resolve(root, ".venv/Scripts/python.exe"), ["-B", "-X", "utf8", "-c", fixture], {
    cwd: resolve(root, "backend"), windowsHide: true, stdio: ["pipe", "pipe", "inherit"],
    env: { ...process.env, TEST_CHAT_STUB: mockAI ? "1" : cloudAI ? "0" : "flow",
      DEEPSEEK_API_KEY: cloudAI ? process.env.DEEPSEEK_API_KEY || "" : "" }
  })
  const closed = once(server, "close")
  const lines = createInterface({ input: server.stdout })
  const deadline = setTimeout(() => server.kill(), 150000).unref()
  try {
    const [port] = await Promise.race([
      once(lines, "line"),
      closed.then(([code]) => { throw Error("Flask 启动失败，退出码 " + code) })
    ])
    assert.match(port, /^[1-9]\d{0,4}$/)
    installWx("http://127.0.0.1:" + port)
    const api = require(resolve(mini, "services/api"))
    const consent = await api.acceptConsents({
      privacy_policy_accepted: true, user_agreement_accepted: true, health_data_consent: true
    })
    assert.equal(consent.code, 0, consent.message)
    onlyCall("POST", "/auth/wechat-login")
    onlyCall("PUT", "/me/consents")
    await chat()
    if (cloudAI || mockAI || process.argv.includes("--ai-only")) return
    // A past Beijing date also tests date propagation without a midnight race.
    const date = new Date(Date.now() + 8 * 3600000 - 86400000).toISOString().slice(0, 10)
    await training(date)
    await lipids(date)
    const review=mount("review")
    review.setData({date,days:7,values:{hip:93}})
    await review.save()
    await review.refresh()
    assert.equal(review.data.info.body.details[0].metrics.hip,93)
    assert.equal(review.data.info.training.records[0].volume,2560)
    assert.ok(review.data.review.stats.find(x=>x.key==="tc"))
    console.log("PASS 成长分析、围度保存、周报训练容量和血脂统计")
    assert.equal(review.data.info.training.records[0].strength.epley,50.7)
    const daily=mount("daily")
    await daily.compareNext()
    assert.equal(daily.data.compareData?.status,"insufficient",daily.data.compareError)
    await daily.openPlanner()
    assert.equal(daily.data.planOptions.length,8,daily.data.planError)
    for(const i of [0,1,2])daily.toggleIngredient({currentTarget:{dataset:{i}}})
    const record=(await api.getTodayRecord()).data.record
    daily.setData({planForm:{calories:"520",protein_g:"30",salt:"1"},currentRecordId:record.id})
    await daily.solveMeal()
    assert.equal(daily.data.planDraft?.foods.length,3,daily.data.planError)
    daily.acceptPlan()
    assert.equal(daily.data.mealForm.foods.length,3)
    assert.equal(daily.data.mealForm.meal_type,"lunch")
    assert.ok(daily.data.mealForm.foods.every(f=>f.result?.auto.calories))
    assert.equal((await api.getMeals(record.id)).data.meals.length,0)
    await daily.saveMeal()
    assert.equal((await api.getMeals(record.id)).data.meals[0].foods.length,3,lastToast)
    daily.onUnload()
    console.log("PASS 次日预测门槛、单侧力量、配餐草稿确认后保存与回读")
    await reports(date, api)
    await require("./test-web-algorithms.cjs")(port,storage.get("access_token"),date)
    // Populate the isolated user's history through the same API the page uses.
    const today=new Date(Date.now()+28800000).toISOString().slice(0,10)
    for(let k=32;k>=0;--k){
      const d=new Date(Date.parse(today)-k*86400000).toISOString().slice(0,10)
      const r=k?(await api.createDailyRecord(d)).data.record:record
      const res=await api.updateVitals(r.id,{fasting_glucose:5+0.1*(k%7),weight_kg:71,measured_at:d+"T00:00:00"})
      assert.equal(res.code,0,res.message)
    }
    const trend=mount("daily")
    await trend.loadPredictionData()
    assert.equal(trend.data.records.predictionList.length,1)
    assert.equal(trend.data.records.predictionList[0].date,new Date(Date.parse(today)+86400000).toISOString().slice(0,10))
    await trend.compareNext()
    assert.equal(trend.data.compareData?.status,"ok",trend.data.compareError)
    assert.equal(trend.data.compareData.validation_count,6)
    assert.ok(trend.data.compareData.effects.length)
    trend.onUnload()
    const ai=mount("ai")
    await ai.loadConversations()
    ai.createNewConversation()
    ai.setPrivate(event({},true))
    await ai.sendQuestion("那天秤上显示几公斤")
    assert.match(ai.data.messages.at(-1).text,/71/)
    assert.match(ai.data.messages.at(-1).modeLabel,/语义检索/)
    console.log("PASS 33 天血糖实测写入、次日回测与贡献、口语化体重查询")
    for (const call of calls) {
      assert.ok(call.status >= 200 && call.status < 300 && call.code === 0, call.message)
      assert.equal(typeof call.message, "string")
    }
    console.log(`PASS ${calls.length} HTTP 请求，模拟微信登录、授权及页面读写`)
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
