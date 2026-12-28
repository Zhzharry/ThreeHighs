const api = require("../../services/api")

const contexts = [
  { key: "morning", label: "晨间" },
  { key: "evening", label: "晚间" },
  { key: "fasting", label: "空腹" },
  { key: "postmeal", label: "餐后" },
  { key: "premeal", label: "餐前" },{ key: "post1h", label: "餐后1小时" },
  { key: "post2h", label: "餐后2小时" },{ key: "bedtime", label: "睡前" },{ key: "random", label: "随机" },
  { key: "before_exercise", label: "运动前" },
  { key: "after_exercise", label: "运动后" },
  { key: "lab", label: "化验" },
  { key: "other", label: "其他" }
]
const filters = [{ key: "", label: "全部场景" }, ...contexts, { key: "unknown", label: "未注明" }]
const metrics = [
  { key: "systolic_pressure", short: "收缩压", unit: "mmHg", integer: true },
  { key: "diastolic_pressure", short: "舒张压", unit: "mmHg", integer: true },
  { key: "pulse", short: "脉搏", unit: "次/分", integer: true },
  { key: "glucose", short: "血糖", unit: "mmol/L" },
  { key: "tc", short: "TC", label: "总胆固醇", unit: "mmol/L" },
  { key: "tg", short: "TG", label: "甘油三酯", unit: "mmol/L" },
  { key: "ldl", short: "LDL-C", label: "低密度脂蛋白胆固醇", unit: "mmol/L" },
  { key: "hdl", short: "HDL-C", label: "高密度脂蛋白胆固醇", unit: "mmol/L" }
]
const sources = { manual: "手动记录", daily: "每日记录", report: "体检报告" }
const pageSize = 12
const chartSize = 6
const validTime = value => /^([01]\d|2[0-3]):[0-5]\d$/.test(value)
const thousandths = value => Math.round(Number(value) * 1000)

function chinaNow() {
  const stamp = new Date(Date.now() + 8 * 3600000).toISOString()
  return { date: stamp.slice(0, 10), time: stamp.slice(11, 16) }
}

function validDate(date, today) {
  if (!/^[1-9]\d{3}-\d{2}-\d{2}$/.test(date) || date > today) return false
  const stamp = Date.parse(date + "T00:00:00Z")
  return Number.isFinite(stamp) && new Date(stamp).toISOString().slice(0, 10) === date
}

function startDate(date, days) {
  return new Date(Date.parse(date + "T00:00:00Z") - (days - 1) * 86400000).toISOString().slice(0, 10)
}

function hasReading(entry, key) {
  const value = entry[key]
  return value != null && String(value).trim() !== "" && Number.isFinite(Number(value))
}

function normalize(entry, index) {
  const scene = contexts.find(c => c.key === entry.context) || filters[filters.length - 1]
  return {
    ...entry, index, context: scene.key, scene: scene.label,
    editable: entry.source === "manual" && entry.id != null && entry.id !== "",
    flags: Array.isArray(entry.flags) ? entry.flags.filter(Boolean) : []
  }
}

function historyRow(entry) {
  return {
    index: entry.index, date: entry.date || "日期未注明", time: entry.time || "",
    scene: entry.scene, source: sources[entry.source] || "来源未注明",
    flags: entry.flags, note: entry.note || "", editable: entry.editable,
    readings: metrics.filter(m => hasReading(entry, m.key)).map(m => ({
      label: m.short, value: entry[m.key], unit: m.unit
    }))
  }
}

// The API's aggregate stats can span several contexts. Keep every series separate.
function seriesFor(rows, key, focus, offset) {
  const groups = new Map()
  rows.forEach(entry => {
    if (!hasReading(entry, key)) return
    if (!groups.has(entry.context)) groups.set(entry.context, [])
    groups.get(entry.context).push(entry)
  })
  const summaries = []
  groups.forEach((items, context) => {
    const values = items.map(item => Number(item[key]))
    summaries.push({
      context, scene: items[0].scene, count: values.length,
      avg: Math.round(values.reduce((sum, v) => sum + thousandths(v), 0) / (10 * values.length)) / 100,
      min: Math.min(...values), max: Math.max(...values),
      latest: values[0], date: items[0].date || "", time: items[0].time || ""
    })
  })
  const selected = summaries.find(item => item.context === focus) || summaries[0]
  if (!selected) return { summaries, selected: null, points: [], offset: 0 }
  const items = groups.get(selected.context)
  const points = items.slice(offset, offset + chartSize).reverse().map(entry => ({
    index: entry.index, day: entry.date ? entry.date.slice(5) : "—", time: entry.time || "—",
    value: Number(entry[key]),
    height: selected.max > 0 ? Math.round(132 * Number(entry[key]) / selected.max) : 0
  }))
  return { summaries, selected, points, offset, hasOlder: offset + chartSize < items.length }
}

// Without session IDs a day with multiple candidates has no reliable pairing.
function exercisePair(rows, key) {
  const days = new Map()
  for (const entry of rows) {
    if (!entry.date || !["before_exercise", "after_exercise"].includes(entry.context)) continue
    if (!days.has(entry.date)) days.set(entry.date, { before_exercise: [], after_exercise: [] })
    days.get(entry.date)[entry.context].push(entry)
  }
  for (const [date, day] of days) {
    if (day.before_exercise.length !== 1 || day.after_exercise.length !== 1) continue
    const before = day.before_exercise[0]
    const after = day.after_exercise[0]
    if (!validTime(before.time) || !validTime(after.time) || before.time >= after.time) continue
    if (!hasReading(before, key) || !hasReading(after, key)) continue
    const diff = (thousandths(after[key]) - thousandths(before[key])) / 1000
    return { date, before: before[key], after: after[key], from: before.time, to: after.time,
      diff: diff > 0 ? "+" + diff : String(diff) }
  }
  return null
}

function payload(form) {
  if (!validDate(form.date, chinaNow().date) || (form.time && !validTime(form.time))) throw new Error("请检查测量日期和时间")
  if (!contexts.some(c => c.key === form.context)) throw new Error("请选择测量场景")
  const data = { date: form.date, time: form.time || null, context: form.context, note: form.note.trim() }
  if (data.note.length > 500) throw new Error("备注最多填写 500 字")
  let count = 0
  for (const m of metrics) {
    const value = String(form[m.key]).trim()
    data[m.key] = null
    if (!value) continue
    const pattern = m.integer ? /^\d+$/ : /^(?:\d+\.?\d*|\.\d+)$/
    if (!pattern.test(value) || !Number.isFinite(Number(value)) || Number(value) <= 0) {
      throw new Error(m.short + (m.integer ? "请填写正整数" : "请填写大于零的数值"))
    }
    if (/\.\d{4}/.test(value)) throw new Error(m.short + "最多填写三位小数")
    data[m.key] = Number(value)
    count++
  }
  if (!count) throw new Error("请至少填写一项测量值")
  return data
}

async function request(path, method, data) {
  const result = await api.request(path, data ? { method, data } : { method })
  if (!result || result.code !== 0) {
    const message = (result && result.message) || "请求未成功，请重试"
    const field = metrics.find(m => message.startsWith(m.key + " "))
    throw new Error(field ? message.replace(field.key, field.short) : message)
  }
  return result.data
}

Page({
  data: {
    date: "", today: "", days: 30, ranges: [1, 7, 30, 90],
    contexts, filters, metrics, filter: "", metric: metrics[0],
    loading: true, saving: false, error: "", form: null, formError: "",
    history: [], chart: {}, pair: null, flaggedOnly: false
  },

  onLoad(options = {}) {
    const today = chinaNow().date
    this.rows = []
    this.version = 0
    this.setData({ today, date: validDate(options.date, today) ? options.date : today })
    return this.load()
  },

  onUnload() {
    this.closed = true
    this.version++
    this.rows = []
  },

  async onPullDownRefresh() {
    try {
      if (!this.data.form && !this.data.saving) await this.load()
    } finally {
      wx.stopPullDownRefresh()
    }
  },

  async load({ completed = "", focus = "" } = {}) {
    const version = ++this.version
    const { date, days } = this.data
    this.setData({ loading: true, error: "", today: chinaNow().date, start: startDate(date, days) })
    try {
      const result = await request("/monitoring?date=" + date + "&days=" + days, "GET")
      if (version !== this.version) return
      if (!result || !Array.isArray(result.entries)) throw new Error("无法读取测量记录，请重试")
      this.rows = result.entries.map(normalize)
      this.refreshView(focus)
      this.setData({ loading: false })
    } catch (error) {
      if (version !== this.version) return
      this.rows = []
      const message = completed ? completed + "，暂时无法刷新记录，请重新加载。" : error.message || "加载失败，请重试"
      this.setData({ loading: false, error: message, history: [], chart: {}, pair: null })
    }
  },

  changeDate(e) {
    const date = e.detail.value
    if (this.data.saving || !validDate(date, chinaNow().date)) return
    this.setData({ date, filter: "", flaggedOnly: false })
    return this.load()
  },

  changeDays(e) {
    const days = Number(e.currentTarget.dataset.days)
    if (this.data.saving || !this.data.ranges.includes(days)) return
    this.setData({ days, flaggedOnly: false })
    return this.load()
  },

  filteredRows() {
    return this.rows.filter(row => !this.data.filter || row.context === this.data.filter)
  },

  refreshView(focus = "") {
    const rows = this.filteredRows()
    const available = metrics.filter(m => rows.some(row => hasReading(row, m.key)))
    const metric = available.find(m => m.key === this.data.metric.key) || available[0] || this.data.metric
    const flagged = rows.filter(r => r.flags.length).length
    this.setData({
      count: this.rows.length, flagged, filteredCount: rows.length, metric,
      flaggedOnly: flagged > 0 && this.data.flaggedOnly,
      filterIndex: filters.findIndex(c => c.key === this.data.filter),
      metricOptions: metrics.map(m => ({ ...m, available: available.includes(m) }))
    })
    this.updateChart(focus)
    this.showHistory()
  },

  changeFilter(e) {
    const scene = filters[Number(e.detail.value)]
    this.setData({ filter: scene.key, flaggedOnly: false })
    this.refreshView()
  },

  updateChart(focus = "", offset = 0) {
    const key = this.data.metric.key
    const rows = this.filteredRows()
    this.setData({ chart: seriesFor(rows, key, focus, offset), pair: this.data.filter ? null : exercisePair(rows, key) })
  },

  changeMetric(e) {
    this.setData({ metric: metrics.find(m => m.key === e.currentTarget.dataset.key) })
    this.updateChart()
  },

  focusScene(e) {
    this.updateChart(e.currentTarget.dataset.key)
  },

  moveChart(e) {
    const { selected, offset } = this.data.chart
    const next = offset + Number(e.currentTarget.dataset.step) * chartSize
    if (selected && next >= 0 && next < selected.count) this.updateChart(selected.context, next)
  },

  showHistory(more = false) {
    const rows = this.filteredRows().filter(r => !this.data.flaggedOnly || r.flags.length)
    const limit = (more ? this.data.history.length : 0) + pageSize
    this.setData({ history: rows.slice(0, limit).map(historyRow), historyCount: rows.length })
  },

  moreHistory() {
    this.showHistory(true)
  },

  toggleFlags() {
    this.setData({ flaggedOnly: !this.data.flaggedOnly })
    this.showHistory()
  },

  openForm(e) {
    if (this.data.saving || this.data.loading) return
    const index = e.currentTarget.dataset.index
    const entry = index == null ? null : this.rows[index]
    if (index != null && (!entry || !entry.editable)) return
    const now = chinaNow()
    const form = {
      date: (entry && entry.date) || this.data.date,
      time: entry ? entry.time || "" : this.data.date === now.date ? now.time : "",
      context: (entry ? entry.context : this.data.filter) || "", note: (entry && entry.note) || ""
    }
    for (const m of metrics) form[m.key] = entry && hasReading(entry, m.key) ? String(entry[m.key]) : ""
    this.editId = entry ? entry.id : null
    this.timeChosen = false
    this.setData({ form, editing: !!entry, today: now.date, formError: "" })
  },

  editField(e) {
    if (this.data.saving) return
    const { key, scene } = e.currentTarget.dataset
    const patch = { ["form." + key]: scene || e.detail.value, formError: "" }
    if (key === "date" && !this.data.editing && !this.timeChosen) patch["form.time"] = ""
    if (key === "time") this.timeChosen = true
    this.setData(patch)
  },

  clearTime() {
    if (!this.data.saving) this.setData({ "form.time": "", formError: "" })
  },

  cancelForm() {
    if (!this.data.saving) this.setData({ form: null, formError: "" })
  },

  async save() {
    if (this.data.saving || !this.data.form) return
    let data
    try {
      data = payload(this.data.form)
    } catch (error) {
      this.setData({ formError: error.message })
      return
    }
    return this.write(this.editId, data)
  },

  remove(e) {
    const row = this.rows[e.currentTarget.dataset.index]
    if (!row || !row.editable || this.data.saving) return
    wx.showModal({
      title: "删除这次测量？",
      content: [row.date, row.time, row.scene].filter(Boolean).join(" ") + " 的所有测量值将被删除，无法恢复。",
      confirmText: "删除", confirmColor: "#b44236",
      success: result => {
        if (result.confirm && !this.closed && this.rows[row.index] === row) return this.write(row.id)
      }
    })
  },

  async write(id, data) {
    if (this.data.saving) return
    const method = !data ? "DELETE" : id == null ? "POST" : "PUT"
    const path = "/monitoring" + (id == null ? "" : "/" + encodeURIComponent(id))
    this.setData({ saving: true, formError: "" })
    try {
      await request(path, method, data)
      if (this.closed) return
      if (data) {
        const { date, start, filter } = this.data
        const metric = data[this.data.metric.key] != null ? this.data.metric : metrics.find(m => data[m.key] != null)
        this.setData({
          form: null, metric, flaggedOnly: false, filter: filter === data.context ? filter : "",
          date: data.date < start || data.date > date ? data.date : date
        })
      }
      const completed = data ? "已保存" : "已删除"
      wx.showToast({ title: completed, icon: "success" })
      await this.load({ completed, focus: data ? data.context : "" })
    } catch (error) {
      if (this.closed) return
      const message = error.message || "操作失败，请重试"
      if (data) this.setData({ formError: message })
      else wx.showToast({ title: message, icon: "none" })
    } finally {
      if (!this.closed) this.setData({ saving: false })
    }
  }
})
