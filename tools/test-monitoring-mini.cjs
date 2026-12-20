const assert = require("node:assert/strict")
const fs = require("node:fs")
const path = require("node:path")
const { execFileSync } = require("node:child_process")

const root = path.resolve(__dirname, "../frontend/miniprogram")
const pagePath = "./pages/monitoring/index"
const read = ext => fs.readFileSync(path.join(root, pagePath + "." + ext), "utf8")
const source = read("js")
const date = "2024-02-29"
const event = (dataset = {}, value) => ({ currentTarget: { dataset }, detail: { value } })
const result = entries => ({ code: 0, message: "success", data: {
  date, days: 30, entries, stats: { glucose: { avg: 999 } }
} })
const manual = (id, time, context, fields) => ({
  id, date, time, source: "manual", context, flags: [], ...fields
})
const samples = [
  manual(8, "18:30", "postmeal", { glucose: 7.2, flags: ["测试标记"] }),
  manual(7, "12:00", "after_exercise", { pulse: 91, glucose: 5.123 }),
  manual(6, "10:00", "before_exercise", { pulse: 70, glucose: 5.124 }),
  manual(5, "08:20", "morning", { systolic_pressure: 115, diastolic_pressure: 78, pulse: 68 }),
  manual(4, "07:10", "fasting", { glucose: 5.01, note: "测试" }),
  { id: "daily-1", date, time: "07:00", source: "daily", context: "fasting", glucose: 5 },
  { id: "report-1", date, time: null, source: "report", context: "lab",
    tc: 4.56, tg: 1.1, ldl: 2.123, hdl: 1.3, flags: ["报告标记"] },
  manual(1, null, "other", { date: "2024-02-28", tc: 3.8, note: null, flags: null })
]

function mount(entries = samples) {
  let page
  const calls = []
  const ui = {
    toasts: [], stopped: 0,
    showModal: options => { ui.modal = options },
    showToast: options => ui.toasts.push(options.title),
    stopPullDownRefresh: () => ui.stopped++
  }
  const api = {
    reply: async () => result(entries),
    request(url, options) {
      calls.push({ url, ...options })
      return api.reply(url, options)
    }
  }
  Function("require", "Page", "wx", source)(name => {
    assert.equal(name, "../../services/api")
    return api
  }, config => { page = config }, ui)
  page.setData = function (patch) {
    for (const [key, value] of Object.entries(patch)) {
      const keys = key.split(".")
      const leaf = keys.pop()
      keys.reduce((parent, k) => parent[k], this.data)[leaf] = value
    }
  }
  const field = (key, value) => page.editField(event({ key }, value))
  const scene = key => page.editField(event({ key: "context", scene: key }))
  const filter = key => page.changeFilter(event({}, String(page.data.filters.findIndex(c => c.key === key))))
  const metric = key => page.changeMetric(event({ key }))
  return { page, data: page.data, api, calls, ui, field, scene, filter, metric }
}

function checkFiles() {
  assert.equal(JSON.parse(read("json")).navigationBarTitleText, "三高监测")
  const { page } = mount()
  for (const [, name] of read("wxml").matchAll(/(?:bind|catch):?\w+="(\w+)"/g)) {
    assert.equal(typeof page[name], "function", "missing handler " + name)
  }
  const compiler = process.env.WX_COMPILER || "D:/program/tool/微信web开发者工具/code/package.nw/node_modules/wcc-exec"
  if (!process.env.WX_COMPILER && !fs.existsSync(compiler)) {
    console.log("SKIP WeChat compilers unavailable")
    return
  }
  for (const [tool, ext] of [["wcc", "wxml"], ["wcsc", "wxss"]]) {
    execFileSync(path.join(compiler, tool + ".exe"), [pagePath + "." + ext],
      { cwd: root, maxBuffer: 16 * 1024 * 1024 })
  }
  console.log("PASS monitoring JSON, handlers, WXML and WXSS")
}

async function trends() {
  const { page, data, calls, filter, metric } = mount()
  await page.onLoad({ date })
  assert.deepEqual(calls, [{ url: "/monitoring?date=2024-02-29&days=30", method: "GET" }])
  assert.equal(data.start, "2024-01-31")
  assert.equal(data.count, 8)
  assert.equal(data.flagged, 2)
  assert.equal(data.chart.selected.latest, 115)
  metric("glucose")
  assert.equal(data.chart.summaries.length, 4)
  page.focusScene(event({ key: "fasting" }))
  assert.deepEqual(data.chart.selected, { context: "fasting", scene: "空腹", count: 2, avg: 5.01,
    min: 5, max: 5.01, latest: 5.01, date, time: "07:10" })
  assert.deepEqual(data.chart.points.map(p => p.value), [5, 5.01])
  assert.equal(data.pair.diff, "-0.001")
  metric("pulse")
  assert.deepEqual(data.pair, { date, from: "10:00", to: "12:00", before: 70, after: 91, diff: "+21" })
  filter("fasting")
  assert.equal(data.pair, null)
  assert.equal(data.metric.key, "glucose")
  assert.deepEqual(data.history.map(row => row.index), [4, 5])
  filter("lab")
  assert.deepEqual(data.history[0].readings.map(m => m.label), ["TC", "TG", "LDL-C", "HDL-C"])
  metric("ldl")
  assert.equal(data.chart.selected.latest, 2.123)
  assert.equal(data.metric.unit, "mmol/L")
  filter("evening")
  assert.equal(data.chart.selected, null)
  assert.equal(data.historyCount, 0)
  filter("")
  page.toggleFlags()
  assert.deepEqual(data.history.map(row => row.index), [0, 6])
  assert.equal(data.history[1].flags[0], "报告标记")
  assert.equal(calls.length, 1)
  for (const extra of [
    [manual(9, "09:00", "before_exercise", { pulse: 71 }), ...samples],
    [manual(10, null, "before_exercise", { pulse: 70 }), samples[1]],
    [samples[1], { ...samples[2], time: "12:01" }],
    [samples[1], { ...samples[2], date: "2024-02-28" }]
  ]) {
    const test = mount(extra)
    await test.page.onLoad({ date })
    test.metric("pulse")
    assert.equal(test.data.pair, null)
  }
  console.log("PASS separate glucose contexts, lipids, flags, same-day exercise pairing and exclusions")
}

async function writes() {
  const { page, data, calls, api, ui, field, scene, filter } = mount()
  await page.onLoad({ date })
  for (const index of [5, 6]) {
    page.openForm(event({ index }))
    page.remove(event({ index }))
    assert.equal(data.form, null)
    assert.equal(ui.modal, undefined)
  }
  page.openForm(event())
  await page.save()
  assert.match(data.formError, /场景/)
  scene("lab")
  await page.save()
  assert.match(data.formError, /至少/)
  field("pulse", "22.1")
  await page.save()
  assert.match(data.formError, /正整数/)
  field("pulse", "")
  field("tg", "1.1234")
  await page.save()
  assert.match(data.formError, /三位/)
  assert.equal(calls.length, 1)
  field("tg", "1.123")
  field("time", "08:40")
  field("note", " 合成记录 ")
  api.reply = async () => ({ code: 40001, message: "校验失败" })
  await page.save()
  assert.equal(data.formError, "校验失败")
  assert.equal(data.form.tg, "1.123")
  api.reply = async () => result(samples)
  await Promise.all([page.save(), page.save()])
  assert.equal(calls.length, 4)
  assert.deepEqual(calls[2], { url: "/monitoring", method: "POST", data: {
    date, time: "08:40", context: "lab", systolic_pressure: null, diastolic_pressure: null,
    glucose: null, pulse: null, tc: null, tg: 1.123, ldl: null, hdl: null, note: "合成记录"
  } })
  assert.deepEqual(calls[3], calls[0])
  assert.equal(data.form, null)
  filter("other")
  const index = data.history[0].index
  page.openForm(event({ index }))
  assert.equal(data.form.time, "")
  field("tc", "")
  field("hdl", "1.2")
  await page.save()
  const put = calls.at(-2)
  assert.equal(put.method, "PUT")
  assert.equal(put.url, "/monitoring/1")
  assert.equal(put.data.time, null)
  assert.equal(put.data.tc, null)
  assert.equal(put.data.hdl, 1.2)
  assert.deepEqual(Object.keys(put.data), Object.keys(calls[2].data))
  page.remove(event({ index }))
  ui.modal.success({ confirm: false })
  assert.equal(calls.length, 6)
  page.remove(event({ index }))
  await ui.modal.success({ confirm: true })
  assert.deepEqual(calls.at(-2), { url: "/monitoring/1", method: "DELETE" })
  assert.deepEqual(calls.at(-1), calls[0])
  console.log("PASS manual-only CRUD, validation, null clearing, duplicate submit guard, confirmation and refetch")
}

async function retryAfterWrite() {
  const { page, data, api, calls, field, scene } = mount([])
  await page.onLoad({ date })
  page.openForm(event())
  scene("fasting")
  field("glucose", "5.35")
  field("time", "07:00")
  page.clearTime()
  api.reply = async (url, options) => {
    if (options.method === "POST") return { code: 0, data: { id: 2 } }
    throw new Error("模拟刷新失败")
  }
  await page.save()
  assert.equal(calls[1].data.time, null)
  assert.equal(data.form, null)
  assert.match(data.error, /已保存.*重新加载/)
  api.reply = async () => result([manual(2, null, "fasting", { glucose: 5.35 })])
  await page.load(event())
  assert.deepEqual(calls.map(c => c.method), ["GET", "POST", "GET", "GET"])
  assert.equal(data.chart.selected.latest, 5.35)
  console.log("PASS successful save followed by failed refresh retries GET only")
}

async function loading() {
  const many = Array.from({ length: 25 }, (_, i) => manual(i + 1, "07:00", "morning", { pulse: 90 - i }))
  const { page, data, calls, api, ui } = mount(many)
  await page.onLoad({ date: "2024-02-31" })
  assert.equal(data.date, data.today)
  assert.equal(data.history.length, 12)
  page.moreHistory()
  assert.equal(data.history.length, 24)
  assert.deepEqual(data.chart.points.map(p => p.value), [85, 86, 87, 88, 89, 90])
  page.moveChart(event({ step: "1" }))
  assert.equal(data.chart.points.at(-1).value, 84)
  page.moveChart(event({ step: "-1" }))
  assert.equal(data.chart.offset, 0)
  let resolveOld
  api.reply = () => new Promise(resolve => { resolveOld = resolve })
  const old = page.changeDays(event({ days: "90" }))
  api.reply = async () => result([])
  await page.changeDate(event({}, date))
  assert.equal(calls.at(-1).url, "/monitoring?date=2024-02-29&days=90")
  resolveOld(result(many))
  await old
  assert.equal(data.count, 0)
  await page.changeDays(event({ days: 1 }))
  assert.equal(data.start, date)
  api.reply = async () => { throw new Error("网络异常") }
  await page.onPullDownRefresh()
  assert.equal(data.error, "网络异常")
  assert.equal(ui.stopped, 1)
  api.reply = async () => result([{ id: null, context: null, date: null, source: null, glucose: null, flags: null }])
  await page.load()
  assert.equal(data.error, "")
  assert.equal(data.history[0].editable, false)
  assert.equal(data.chart.selected, null)
  console.log("PASS paging, date range, stale responses, retry, empty and nullable records")
}

async function run() {
  checkFiles()
  await trends()
  await writes()
  await retryAfterWrite()
  await loading()
}
run().catch(error => { console.error(error); process.exitCode = 1 })
