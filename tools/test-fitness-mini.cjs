// node tools/test-fitness-mini.cjs — no network or filesystem writes.
const assert = require("node:assert/strict")
const fs = require("node:fs")
const path = require("node:path")
const vm = require("node:vm")
const { test } = require("node:test")
const base = path.resolve(__dirname, "../frontend/miniprogram/pages/fitness/index")
const js = fs.readFileSync(base + ".js", "utf8")
const template = fs.readFileSync(base + ".wxml", "utf8")
const clone = x => JSON.parse(JSON.stringify(x))
const ev = (dataset = {}, value) => ({ currentTarget: { dataset }, detail: { value } })
const ok = data => ({ code: 0, data, message: "success" })
const date = "2026-02-01"
const ex = { name: "测试 A&B", mode: "per_side", equipment: "测试", sets: [{ weight_kg: 40, reps: 8 }] }
const other = { name: "测试二", mode: "timed", sets: [{ weight_kg: 0, reps: 0, seconds: 60 }] }
const workout = { id: 7, name: "模拟", date, weight_kg: 65, duration_min: 45, intensity: "general", exercises: [ex, other] }

async function setup({ id = 5, storage = new Map(), plans = [], list, baseUrl } = {}) {
  let page
  const state = {
    storage, calls: [], tips: [], now: Date.parse("2026-01-31T16:01:00Z"), confirm: true,
    overview: {
      date, weight_kg: 65, height_cm: 170, goal: null, training_dates: [date],
      measurements: [
        { date: "2026-01-31", weight_kg: 66, source: "daily" },
        { date, weight_kg: 65, source: "fitness", waist_cm: 78, body_fat_pct: 21, height_cm: 170 }
      ],
      energy: { baseline_kcal: null, complete: false, deficit_kcal: null, missing_meal_calories: false, meal_revision: "rev-A" }
    }
  }
  const api = {
    getRuntimeConfig: baseUrl ? () => ({ apiBaseUrl: baseUrl }) : undefined,
    getMineProfile: async () => ok({ user: { id } }),
    async request(url, { method, data }) {
      state.calls.push(clone({ url, method, data }))
      if (state.fail) return { code: 40001, message: "模拟错误" }
      if (state.intercept) {
        const reply = state.intercept(url, method, data)
        if (reply) return reply
      }
      if (url.startsWith("/fitness/overview?")) return ok(clone(state.overview))
      if (url.startsWith("/fitness/plans?")) return ok({ items: clone(plans) })
      if (url.startsWith("/fitness/workouts?")) {
        return ok(list ? list(url) : { total: 0, items: [], summary: { count: 0 } })
      }
      assert.notEqual(method, "GET")
      return ok(true)
    }
  }
  const wx = {
    showToast: v => state.tips.push(v.title),
    showModal: v => v.success({ confirm: state.confirm }),
    getStorageSync: key => storage.get(key),
    setStorageSync: (key, v) => storage.set(key, clone(v)),
    removeStorageSync: key => storage.delete(key),
    pageScrollTo() { state.scrollTab = page.data.tab }, stopPullDownRefresh() {}, navigateTo: v => { state.nav = v.url }
  }
  vm.runInNewContext(js, {
    Page: options => { page = options }, wx,
    require(name) {
      if (name === "../../services/api") return api
      assert.equal(name, "../../services/exercises")
      return [{ name: ex.name, group: "背部", mode: ex.mode, equipment: "器械" }, ...require(path.resolve(__dirname, "../frontend/miniprogram/services/exercises"))]
    },
    Date: class extends Date { static now() { return state.now } },
    setTimeout: fn => { state.delayed = fn; return 1 }, clearTimeout: () => { state.delayed = null },
    setInterval: fn => { state.tick = fn; return 1 }, clearInterval: () => { state.tick = null }
  })
  page.setData = (changes, complete) => {
    for (const [name, value] of Object.entries(changes)) {
      const keys = name.replace(/\[(\d+)\]/g, ".$1").split(".")
      const last = keys.pop()
      const parent = keys.reduce((data, key) => data[key], page.data)
      parent[last] = clone(value)
    }
    if (complete) complete()
  }
  page.onLoad()
  await page.onShow()
  assert.equal(page.data.error, "")
  Object.assign(state, {
    p: page, d: page.data, writes: () => state.calls.filter(c => c.method !== "GET"),
    edit: (key, value, i, j) => page.editInput(ev({ key, i, j }, value)),
    field: (key, value) => page.input(ev({ key: "fields." + key }, value)),
    act: (action, j, i = 0) => page.exerciseAction(ev({ action, i, j }))
  })
  return state
}

test("模板事件、配置、北京时间与所选日三高入口", async () => {
  const state = await setup()
  const { p, d, calls } = state
  assert.ok(JSON.parse(fs.readFileSync(base + ".json", "utf8")).navigationBarTitleText)
  for (const [, handler] of template.matchAll(/(?:bind|catch):?\w+="(\w+)"/g)) {
    assert.equal(typeof p[handler], "function", handler)
  }
  assert.equal(d.date, date)
  assert.equal(calls[0].url, "/fitness/overview?date=2026-02-01&days=30")
  assert.equal(d.week[6].trained, true)
  assert.equal(d.chart.change, -1)
  await p.changeDate(ev({ date: "2026-01-31" }))
  p.monitor()
  assert.equal(state.nav, "/pages/monitoring/index?date=2026-01-31")
})

test("双侧容量、仅提交已完成组、计时跨后台、草稿和收藏按账号隔离", async () => {
  const s = await setup()
  const { p, d, edit, act, storage } = s
  p.start(ev())
  edit("duration_min", "40")
  p.openLibrary()
  p.favorite(ev({ i: 0 }))
  p.filterLibrary(ev({ group: "收藏" }))
  assert.equal(d.choices.length, 1)
  p.addExercise(ev({ i: 0 }))
  p.closeLibrary()
  edit("weight_kg", "40", 0, 0)
  edit("reps", "8", 0, 0)
  edit("rpe", "7.5", 0, 0)
  for (let i = 0; i < 4; i++) {
    await act("done", i)
    await act("add")
  }
  assert.equal(d.stats.kg, 2560)
  assert.equal(d.rest, "1:00")
  p.onHide()
  s.now += 15000
  await p.onShow()
  assert.equal(d.rest, "0:45")
  s.now += 45000
  s.tick()
  assert.equal(d.rest, "")
  p.onUnload()
  assert.deepEqual([...storage.keys()], ["fitness:v1:5"])
  const second = await setup({ storage, id: 6 })
  assert.equal(second.d.draft, null)
  assert.equal(second.d.favorites.length, 0)
  const next = await setup({ storage })
  next.p.resume()
  assert.equal(next.d.stats.count, 4)
  next.confirm = false
  await next.p.saveEdit()
  assert.equal(next.writes().length, 0)
  next.confirm = true
  await next.p.saveEdit()
  const saved = next.writes()[0]
  assert.equal(saved.url, "/fitness/workouts")
  assert.equal(saved.method, "POST")
  assert.equal(saved.data.exercises[0].sets.length, 4)
  assert.deepEqual(saved.data.exercises[0].sets[0], { weight_kg: 40, reps: 8, rpe: 7.5, rest_seconds: 60 })
  assert.equal(next.d.draft, null)
  assert.equal(storage.get("fitness:v1:5").draft, null)
})

test("自定义动作、单侧、自重、辅助、计时与总重量", async () => {
  const { p, d, act, edit, writes } = await setup()
  p.start(ev())
  edit("duration_min", "20")
  const modes = ["total", "single", "bodyweight", "assisted", "timed"]
  for (const [i, mode] of modes.entries()) {
    p.openLibrary()
    p.input(ev({ key: "custom.name" }, "动作" + i))
    p.customMode(ev({}, Object.keys(d.modes).indexOf(mode)))
    p.addExercise(ev())
    edit("rest_seconds", "0", i, 0)
    edit("weight_kg", "5", i, 0)
    edit("reps", "6", i, 0)
    if (mode === "timed") edit("seconds", "30", i, 0)
    await act("done", 0, i)
  }
  assert.equal(d.stats.kg, 90)
  assert.equal(d.stats.count, 5)
  await p.saveEdit()
  assert.deepEqual(writes()[0].data.exercises[4].sets[0], { weight_kg: 5, reps: 6, seconds: 30, rest_seconds: 0 })
})

test("有氧无动作、失败保留、重试成功", async () => {
  const s = await setup()
  s.p.start(ev({ type: "run" }))
  s.edit("duration_min", 32)
  s.edit("distance_km", "5.2")
  s.fail = true
  await s.p.saveEdit()
  assert.equal(s.tips.at(-1), "模拟错误")
  assert.ok(s.d.draft)
  s.fail = false
  await s.p.saveEdit()
  assert.deepEqual(s.writes()[1].data, { date, name: "跑步", weight_kg: 65, duration_min: 32, intensity: "run", distance_km: 5.2, exercises: [] })
  assert.equal(s.d.draft, null)
})

test("周计划编辑保留其他日期，按计划训练不预勾选", async () => {
  const plans = [{ weekday: 7, name: "周日", exercises: [ex] }, { weekday: 3, name: "周三", exercises: [other] }]
  const { p, d, edit, writes } = await setup({ plans })
  p.editPlan(ev({ i: 0 }))
  edit("name", "改名")
  await p.saveEdit()
  assert.equal(writes()[0].url, "/fitness/plans")
  assert.equal(writes()[0].data.items[0].name, "改名")
  assert.deepEqual(writes()[0].data.items[1], plans[1])
  p.start(ev({ i: 0 }))
  assert.equal(d.stats.pending, 1)
  assert.equal(d.edit.exercises[0].name, ex.name)
  await p.discard()
  await p.deletePlan(ev({ i: 1 }))
  assert.deepEqual(writes()[1].data.items, [plans[0]])
})

test("每日来源只读、体测增删、增重目标、能量完整性和回读", async () => {
  const s = await setup()
  const { p, d, field, writes } = s
  p.openForm(ev({ form: "measurement", i: 1 }))
  assert.equal(d.form, "")
  await p.removeBody(ev({ i: 1 }))
  assert.equal(writes().length, 0)
  p.openForm(ev({ form: "measurement", i: 0 }))
  field("weight_kg", "65.5")
  await p.saveForm()
  assert.deepEqual(writes()[0].data, { date, weight_kg: 65.5, height_cm: 170, waist_cm: 78, body_fat_pct: 21 })
  await p.removeBody(ev({ i: 0 }))
  assert.equal(writes()[1].url, "/fitness/measurements/" + date)
  p.openForm(ev({ form: "goal" }))
  field("target_kg", "65")
  await p.saveForm()
  assert.equal(writes().length, 2)
  field("target_kg", "68")
  field("target_date", "2026-04-01")
  await p.saveForm()
  assert.deepEqual(writes()[2].data, { start_kg: 65, target_kg: 68, target_date: "2026-04-01" })
  await p.removeBody(ev({ goal: true }))
  assert.equal(writes()[3].url, "/fitness/goal")
  p.openForm(ev({ form: "energy" }))
  field("baseline_kcal", "1800")
  field("complete", true)
  field("missing_meal_calories", true)
  await p.saveForm()
  assert.equal(writes().length, 4)
  field("missing_meal_calories", false)
  await p.saveForm()
  assert.deepEqual(writes()[4].data, { date, baseline_kcal: 1800, complete: true, meal_revision: "rev-A" })
  assert.equal(s.calls.filter(c => c.url.startsWith("/fitness/overview?")).length, 6)
})

const wcc = path.join(process.env.WX_COMPILER || "D:/program/tool/微信web开发者工具/code/package.nw/node_modules/wcc-exec", "wcc.exe")
const compiled = {skip: !fs.existsSync(wcc) && "本地未安装微信 WXML 编译器"}
function renderFitness(d) {
  const file = "./pages/fitness/index.wxml"
  const code = require("node:child_process").execFileSync(wcc, [file], {
    cwd: path.resolve(__dirname, "../frontend/miniprogram"), encoding: "utf8", windowsHide: true
  })
  const ctx = { window: {}, console }
  vm.runInNewContext(code, ctx)
  const render = ctx.$gwx(file)
  function flatten(node) {
    return typeof node === "string" ? [node] : [node.tag, ...(node.children || []).flatMap(flatten)]
  }
  return () => flatten(render(clone(d))).join(" ")
}
test("微信编译后的历史页首屏有范围和空状态，筛选展开才挂载原生控件", compiled, async () => {
  const { p, d } = await setup()
  const nodes = renderFitness(d)
  const pending = p.switchTab(ev({ i: 2 }))
  assert.match(nodes(), /训练历史.*读取中/)
  await pending
  assert.match(nodes(), /训练历史.*7 天.*30 天.*90 天.*筛选.*没有匹配的训练.*去记录训练/)
  assert.doesNotMatch(nodes(), /wx-picker|wx-input|0 次训练/)
  p.toggleFilter()
  assert.match(nodes(), /wx-picker.*开始日期.*wx-picker.*结束日期.*wx-input.*查询/)
  p.toggleFilter()
  assert.doesNotMatch(nodes(), /wx-picker|wx-input/)
  Object.assign(d, { history: [workout], total: 1, summary: { count: 1, duration_min: 45 } })
  assert.match(nodes(), /1 次训练.*45 分钟.*模拟/)
  assert.doesNotMatch(nodes(), /没有匹配的训练/)
})

test("历史首屏、取消筛选、按日查看与重置，失败后重试", async () => {
  const s = await setup()
  const { p, d } = s
  await p.switchTab(ev({ i: "2" }))
  assert.equal(s.scrollTab, 2)
  assert.equal(d.filterOpen, false)
  assert.equal(d.historyDays, 30)
  assert.equal(d.applied.start, "2026-01-03")
  assert.equal(d.total, 0)
  assert.equal(d.searching, false)
  await p.selectHistoryRange(ev({ days: "7" }))
  assert.equal(d.applied.start, "2026-01-26")
  p.toggleFilter()
  p.input(ev({ key: "filter.exercise" }, ex.name))
  p.toggleFilter()
  assert.equal(d.filter.exercise, "")
  p.toggleFilter()
  p.input(ev({ key: "filter.start" }, "2026-01-30"))
  await p.search(ev({}, " 高位下拉 "))
  assert.equal(d.applied.exercise, "高位下拉")
  assert.equal(d.filterOpen, false)
  assert.equal(d.historyDays, 0)
  p.toggleFilter()
  p.input(ev({ key: "filter.start" }, "2025-01-01"))
  await p.switchTab(ev({ i: 1 }))
  await p.switchTab(ev({ i: 2 }))
  assert.equal(d.applied.start, "2026-01-30")
  await p.dayHistory()
  assert.equal(d.applied.start, date)
  assert.equal(d.applied.end, date)
  assert.equal(d.filter.exercise, "")
  s.fail = true
  await p.clearFilter()
  assert.equal(d.searchError, "模拟错误")
  assert.equal(d.searching, false)
  s.fail = false
  await p.moreHistory()
  assert.equal(d.historyDays, 30)
  assert.equal(d.searchError, "")
  assert.equal(d.summary.count, 0)
})

test("历史快速切换时，迟到的空列表不能覆盖新范围", async () => {
  const s = await setup({ list: () => ({ items: [workout], total: 1, summary: { count: 1 } }) })
  let done
  s.intercept = () => new Promise(resolve => { done = resolve })
  const pending = s.p.switchTab(ev({ i: 2 }))
  assert.equal(s.d.searching, true)
  s.intercept = null
  await s.p.selectHistoryRange(ev({ days: 90 }))
  done(ok({ items: [], total: 0, summary: { count: 0 } }))
  await pending
  assert.equal(s.d.applied.start, "2025-11-04")
  assert.equal(s.d.history.length, 1)
  assert.equal(s.d.searching, false)
})

test("历史精确筛选、分页 PR、编辑前取整次、删除与日期上限", async () => {
  const { p, d, calls, writes } = await setup({ list(url) {
    const single = url.includes("exercise=")
    const w = clone(workout)
    if (single) w.exercises.pop()
    if (url.includes("page=2")) {
      w.id = 8
      w.exercises[0].sets[0].weight_kg = 50
    }
    return { items: [w], total: single ? 2 : 1, summary: { count: single ? 2 : 1 } }
  } })
  await p.switchTab(ev({ i: 2 }))
  assert.ok(!calls.at(-1).url.includes("exercise="))
  p.input(ev({ key: "filter.exercise" }, " " + ex.name + " "))
  await p.search()
  assert.ok(calls.at(-1).url.endsWith("&exercise=" + encodeURIComponent(ex.name) + "&page=1&page_size=50"))
  assert.equal(d.prs[0].volume, 640)
  await p.moreHistory()
  assert.equal(d.prs[0].kg, 50)
  await p.useHistory(ev({ action: "edit", i: 0 }))
  assert.equal(d.edit.exercises.length, 2)
  assert.ok(!calls.at(-1).url.includes("exercise="))
  await p.saveEdit()
  assert.equal(writes()[0].method, "PUT")
  assert.equal(writes()[0].url, "/fitness/workouts/7")
  assert.deepEqual(writes()[0].data.exercises, [ex, other])
  await p.useHistory(ev({ action: "delete", i: 0 }))
  assert.equal(writes()[1].method, "DELETE")
  p.input(ev({ key: "filter.start" }, "2024-01-01"))
  const before = calls.length
  await p.search()
  assert.equal(calls.length, before)
})

test("切换日期后旧响应不能覆盖新选择，失败后可重试", async () => {
  const s = await setup()
  const first = s.p.changeDate(ev({ date: "2026-01-26" }))
  s.overview.weight_kg = 71
  await s.p.changeDate(ev({ date: "2026-01-28" }))
  await first
  assert.equal(s.d.week[6].key, "2026-01-28")
  assert.equal(s.d.overview.weight_kg, 71)
  s.fail = true
  await s.p.refresh()
  assert.equal(s.d.overview, null)
  assert.equal(s.d.error, "模拟错误")
  s.fail = false
  await s.p.refresh()
  assert.equal(s.d.error, "")
  assert.equal(s.d.overview.weight_kg, 71)
})

test("计时组改训练备注和计划名称后重读，负重、次数、秒数不变，空值才补零", async () => {
  const timed = { weight_kg: 8, reps: 1, seconds: 45 }
  const exercise = { ...other, sets: [timed] }
  let saved = { ...workout, exercises: [exercise] }
  const plans = [{ weekday: 7, name: "计时", exercises: [exercise] }]
  const s = await setup({ plans, list: () => ({ total: 1, items: [clone(saved)], summary: { count: 1 } }) })
  s.intercept = (url, method, data) => {
    if (method === "PUT" && url === "/fitness/workouts/7") saved = { id: 7, ...clone(data) }
    if (method === "PUT" && url === "/fitness/plans") plans[0] = clone(data.items[0])
  }
  await s.p.switchTab(ev({ i: 2 }))
  await s.p.useHistory(ev({ i: 0, action: "edit" }))
  s.edit("note", "只改备注")
  assert.equal(s.d.stats.kg, 0)
  await s.p.saveEdit()
  s.p.expand(ev({ i: 0 }))
  assert.deepEqual(s.d.detail[0].sets[0], timed)
  assert.equal(s.d.history[0].note, "只改备注")
  await s.p.switchTab(ev({ i: 0 }))
  s.p.editPlan(ev({ i: 0 }))
  s.edit("name", "新名称")
  assert.equal(s.d.stats.kg, 0)
  await s.p.saveEdit()
  assert.equal(s.d.plans[0].name, "新名称")
  assert.deepEqual(s.d.plans[0].exercises[0].sets[0], timed)
  s.p.editPlan(ev({ i: 0 }))
  s.p.openLibrary()
  s.p.input(ev({ key: "custom.name" }, "新计时组"))
  s.p.customMode(ev({}, s.d.modeIndexes.timed))
  s.p.addExercise(ev())
  s.edit("seconds", "20", 1, 0)
  await s.p.saveEdit()
  assert.deepEqual(s.d.plans[0].exercises[1].sets[0], { weight_kg: 0, reps: 0, seconds: 20, rest_seconds: 60 })
})

test("能量表单回前台核对版本、保留日消耗，删餐后不恢复旧确认，补齐后可重新勾选", async () => {
  const s = await setup()
  const energy = s.overview.energy
  Object.assign(energy, { complete: true, intake_kcal: 900, baseline_kcal: 1600, deficit_kcal: 700 })
  await s.p.refresh()
  s.p.openForm(ev({ form: "energy" }))
  s.field("baseline_kcal", "1850")
  s.p.onHide()
  Object.assign(energy, { complete: false, intake_kcal: 500, meal_revision: "rev-B", deficit_kcal: null })
  const read = s.p.onShow()
  await s.p.saveForm()
  assert.equal(s.writes().length, 0)
  await read
  assert.equal(s.d.fields.complete, false)
  assert.equal(s.d.fields.baseline_kcal, "1850")
  assert.equal(s.d.overview.energy.intake_kcal, 500)
  await s.p.saveForm()
  assert.deepEqual(s.writes()[0].data, { date, baseline_kcal: 1850, complete: false, meal_revision: "rev-B" })
  assert.equal(s.d.overview.energy.deficit_kcal, null)
  Object.assign(energy, { meal_revision: "rev-C", missing_meal_calories: true })
  await s.p.refresh()
  s.p.openForm(ev({ form: "energy" }))
  Object.assign(energy, { meal_revision: "rev-D", missing_meal_calories: false })
  await s.p.onShow()
  assert.equal(s.d.fields.missing_meal_calories, false)
  s.field("complete", true)
  await s.p.saveForm()
  assert.equal(s.writes()[1].data.complete, true)
  assert.equal(s.writes()[1].data.meal_revision, "rev-D")
})

test("409 后刷新同热量的不同餐食，手动重新确认前不自动写入，读取失败禁止提交", async () => {
  const s = await setup()
  s.overview.energy.intake_kcal = 500
  await s.p.refresh()
  s.p.openForm(ev({ form: "energy" }))
  s.field("baseline_kcal", "1700")
  s.field("complete", true)
  s.intercept = (url, method, data) => {
    if (url === "/fitness/energy" && data.meal_revision === "rev-A") {
      s.overview.energy.meal_revision = "rev-B"
      return { code: 40901, message: "过期" }
    }
  }
  await s.p.saveForm()
  assert.equal(s.writes().length, 1)
  assert.equal(s.d.form, "energy")
  assert.equal(s.d.fields.meal_revision, "rev-B")
  assert.equal(s.d.fields.complete, false)
  assert.equal(s.d.fields.baseline_kcal, "1700")
  s.fail = true
  await s.p.onShow()
  assert.ok(s.d.mealError)
  await s.p.saveForm()
  assert.equal(s.writes().length, 1)
  s.fail = false
  await s.p.refreshEnergy()
  s.field("complete", true)
  await s.p.saveForm()
  assert.deepEqual(s.writes()[1].data, { date, baseline_kcal: 1700, complete: true, meal_revision: "rev-B" })
})

test("清除当前服务和账号的本机运动数据，延迟回调、未完成刷新和卸载均不能回写", async () => {
  const baseUrl = "https://mock.invalid/api/v1"
  const key = "fitness:v1:" + baseUrl + ":5"
  const storage = new Map([
    [key + "0", { draft: { name: "其他账号" } }],
    ["fitness:v1:https://other.invalid/api/v1:5", { draft: { name: "其他服务" } }]
  ])
  const untouched = clone([...storage])
  const s = await setup({ storage, baseUrl })
  s.p.start(ev())
  s.p.openLibrary()
  s.p.favorite(ev({ i: 0 }))
  s.p.addExercise(ev({ i: 0 }))
  s.p.closeLibrary()
  s.edit("note", "模拟草稿")
  s.p.startRest(60)
  s.p.persist()
  const delayed = s.delayed, tick = s.tick
  assert.equal(storage.get(key).draft.note, "模拟草稿")
  assert.equal(storage.get(key).favorites.length, 1)
  const pending = s.p.refresh()
  await s.p.clearLocalFitness()
  await pending
  assert.equal(s.delayed, null)
  assert.equal(s.tick, null)
  delayed()
  tick()
  assert.equal(s.p.storageKey, null)
  assert.equal(s.d.draft, null)
  assert.equal(s.d.edit, null)
  assert.equal(s.d.favorites.length, 0)
  assert.equal(s.d.choices.length, 0)
  assert.equal(s.d.rest, "")
  assert.equal(s.d.overview, null)
  s.p.onHide()
  s.p.onUnload()
  const again = await setup({ storage, baseUrl })
  assert.equal(again.d.draft, null)
  again.p.onUnload()
  assert.deepEqual([...storage], untouched)
})

test("每日体重只读，新增独立健身体测后删除可恢复每日体重", async () => {
  const s = await setup()
  const daily = { date, source: "daily", weight_kg: 72 }
  s.overview.measurements = [daily]
  s.intercept = (url, method, data) => {
    if (url === "/fitness/measurements" && method === "PUT") s.overview.measurements = [{ ...data, source: "fitness" }]
    if (url === "/fitness/measurements/" + date && method === "DELETE") s.overview.measurements = [daily]
  }
  await s.p.refresh()
  assert.equal(s.d.dailyOnly, true)
  assert.match(template, /新增当天健身体测/)
  s.p.openForm(ev({ form: "measurement", create: true }))
  assert.equal(s.d.fields.weight_kg, 72)
  s.field("waist_cm", "83")
  s.field("body_fat_pct", "24")
  await s.p.saveForm()
  assert.deepEqual(s.writes()[0].data, { date, weight_kg: 72, height_cm: 170, waist_cm: 83, body_fat_pct: 24 })
  assert.equal(s.d.rows[0].source, "fitness")
  await s.p.removeBody(ev({ i: 0 }))
  assert.deepEqual(s.d.rows[0], { date, source: "daily", weight_kg: 72 })
  await s.p.removeBody(ev({ i: 0 }))
  assert.equal(s.writes().length, 2)
  s.p.openForm(ev({ form: "measurement", i: 0, create: true }))
  assert.equal(s.d.fields.date, date)
  assert.equal(s.d.fields.weight_kg, 72)
})

test("整场计时跨后台、暂停、继续和时长回填，休息倒计时互不干扰", async () => {
  const s = await setup()
  s.p.start(ev({ type: "walk" }))
  s.p.sessionClock(ev())
  s.p.startRest(30)
  s.now += 31000
  s.tick()
  assert.equal(s.d.rest, "")
  assert.equal(s.d.elapsed, "0:31")
  s.p.onHide()
  s.now += 38000
  await s.p.onShow()
  assert.equal(s.d.elapsed, "1:09")
  s.p.sessionClock(ev())
  s.now += 60000
  s.p.sessionClock(ev())
  s.now += 50000
  s.p.sessionClock(ev({action:"apply"}))
  assert.equal(s.d.elapsed, "1:59")
  assert.equal(s.d.edit.duration_min, 2)
  assert.equal(s.d.draft.runningSince, 0)
  await s.p.saveEdit()
  assert.equal(s.writes()[0].data.duration_min, 2)
  assert(!("elapsedMs" in s.writes()[0].data))
})

test("相同名称不同器械分开统计个人纪录", async () => {
  const second = {...ex, equipment:"不同器械"}
  const s = await setup({list:()=>({items:[{...workout, exercises:[ex,second]}],total:1,summary:{count:1}})})
  await s.p.switchTab(ev({i:2}))
  assert.equal(s.d.prs.length, 2)
})

test("编辑首屏先选动作，快捷四组复制数值，逐组完成再保存", compiled, async () => {
  const {p,d,edit,act,writes} = await setup()
  const nodes = renderFitness(d)
  p.start(ev())
  assert.match(nodes(), /训练类型.*训练日期.*训练动作.*先选一个动作.*高位下拉.*杠铃卧推.*深蹲.*训练时长与体重.*保存本次训练/)
  assert.doesNotMatch(nodes(), /平均心率|运动距离|休息 60 秒|已完成 0 组|组后休息/)
  assert.ok(d.saveHint)
  p.addExercise(ev({quick:0}))
  assert.equal(d.edit.exercises[0].name,"高位下拉")
  assert.match(nodes(), /只填一边.*每侧kg.*次数.*完成.*再加 3 组/)
  edit("weight_kg","40",0,0)
  edit("reps","8",0,0)
  await act("done",0)
  await act("addThree")
  assert.deepEqual(clone(d.stats),{kg:640,count:1,pending:3})
  assert.match(nodes(),/组间休息.*跳过休息.*已完成 1 组/)
  p.restAction(ev({seconds:0}))
  await act("details",1)
  assert.match(nodes(),/组后休息（秒）/)
  edit("rest_seconds","0",0,1)
  await act("done",1)
  assert.equal(d.rest,"")
  await act("done",2)
  await act("done",3)
  assert.match(d.saveHint,/时长/)
  edit("duration_min","40")
  assert.equal(d.saveHint,"")
  p.toggleOptions()
  assert.match(nodes(),/平均心率/)
  assert.deepEqual(clone(d.stats),{kg:2560,count:4,pending:0})
  await p.saveEdit()
  assert.equal(writes()[0].data.exercises[0].sets.length,4)
  assert.equal(writes()[0].data.duration_min,40)
})

test("有氧不要求动作，手填和计时切换保留原值，保存采用所选模式", compiled, async () => {
  const s=await setup()
  const {p,d,edit,writes}=s
  const nodes=renderFitness(d)
  p.start(ev({type:"run"}))
  assert.match(nodes(), /有氧记录.*手动填写.*训练时长.*运动距离/)
  assert.doesNotMatch(nodes(),/训练动作|组间休息|先选一个动作|平均心率/)
  edit("duration_min","60")
  p.durationMode(ev({mode:"clock"}))
  assert.match(nodes(),/0:00.*开始计时/)
  assert.doesNotMatch(nodes(),/训练时长 wx-input/)
  p.sessionClock(ev())
  s.now+=91000
  s.tick()
  assert.match(nodes(),/按 2 分钟计算/)
  p.durationMode(ev({mode:"manual"}))
  assert.equal(d.edit.runningSince,0)
  assert.equal(d.edit.duration_min,"60")
  assert.doesNotMatch(nodes(),/1:31/)
  p.durationMode(ev({mode:"clock"}))
  p.leaveEditor()
  p.resume()
  assert.equal(d.edit.useClock,true)
  await p.saveEdit()
  assert.equal(writes()[0].data.duration_min,2)
  assert.equal(writes()[0].data.useClock,undefined)
})

test("旧草稿保留手填时长和折叠的选填值，周计划不出现计时功能", compiled, async () => {
  const {p,d,writes}=await setup()
  const nodes=renderFitness(d)
  d.draft={...clone(workout),heart_rate:120,distance_km:5,elapsedMs:24000,exercises:[]}
  p.resume()
  assert.equal(d.edit.useClock,false)
  assert.doesNotMatch(nodes(),/0:24|平均心率/)
  assert.match(nodes(),/心率 120/)
  assert.doesNotMatch(nodes(),/距离/)
  p.toggleOptions()
  assert.doesNotMatch(nodes(),/距离/)
  p.addExercise(ev({quick:0}))
  p.editInput(ev({key:"weight_kg",i:0,j:0},"40"))
  p.editInput(ev({key:"reps",i:0,j:0},"8"))
  await p.exerciseAction(ev({action:"done",i:0,j:0}))
  await p.saveEdit()
  assert.equal(writes()[0].data.duration_min,45)
  assert.equal(writes()[0].data.heart_rate,120)
  assert.equal(writes()[0].data.distance_km,5)
  p.editPlan(ev())
  assert.match(nodes(),/编辑周计划.*计划动作.*保存周计划/)
  assert.doesNotMatch(nodes(),/开始计时|训练时体重|组间休息/)
})

test("切换训练类型时仅有氧显示和提交距离，力量历史隐藏旧距离", compiled, async () => {
  const {p,d,edit,act,writes}=await setup({list:()=>({items:[
    {...workout,distance_km:5}, {...workout,id:8,intensity:"run",name:"跑步",distance_km:3}
  ],total:2,summary:{count:2}})})
  const nodes=renderFitness(d)
  p.start(ev({type:"run"}))
  edit("distance_km","5")
  edit("duration_min","40")
  p.toggleOptions()
  for (const type of ["general","vigorous","circuit","walk","run","cycle","swim","general"]) {
    edit("intensity",Object.keys(d.types).indexOf(type))
    if (["walk","run","cycle","swim"].includes(type)) assert.match(nodes(),/运动距离/)
    else assert.doesNotMatch(nodes(),/距离/)
  }
  p.addExercise(ev({quick:0}))
  edit("weight_kg","40",0,0)
  edit("reps","8",0,0)
  await act("done",0)
  await p.saveEdit()
  assert.ok(!("distance_km" in writes()[0].data))
  await p.switchTab(ev({i:2}))
  assert.doesNotMatch(nodes(),/5 km/)
  assert.match(nodes(),/3 km/)
  assert.equal(p.sessions[0].distance_km,5)
})
