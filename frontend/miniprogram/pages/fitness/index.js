const api = require("../../services/api")
const library = require("../../services/exercises")

const modes = {
  per_side: "双侧 · 每侧重量", total: "总重量", single: "单侧 · 一侧一组",
  bodyweight: "自重 · 仅额外负重", assisted: "辅助 · 不计容量", timed: "计时 · 不计容量"
}
const types = {
  general: "常规力量", vigorous: "高强度力量", circuit: "循环训练",
  walk: "步行", run: "跑步", cycle: "骑行", swim: "游泳"
}
const weekdays = ["周一", "周二", "周三", "周四", "周五", "周六", "周日"]
const cardio = key => ["walk", "run", "cycle", "swim"].includes(key)
const dayMs = 86400000
const iso = stamp => new Date(stamp).toISOString().slice(0, 10)
const today = () => iso(Date.now() + 8 * 3600000)
const shift = (date, days) => iso(Date.parse(date + "T00:00:00Z") + days * dayMs)
const weekday = date => new Date(date + "T00:00:00Z").getUTCDay() || 7
const copy = obj => JSON.parse(JSON.stringify(obj))
const text = value => String(value == null ? "" : value).trim()
const tip = title => wx.showToast({ title, icon: "none" })
const top = () => wx.pageScrollTo({ scrollTop: 0, duration: 0 })
const round = n => Math.round(n * 100) / 100
const confirm = (title, content) => new Promise(resolve => wx.showModal({
  title, content, confirmText: "确定", success: r => resolve(r.confirm), fail: () => resolve(false)
}))

async function request(path, method = "GET", data) {
  const result = await api.request("/fitness/" + path, { method, data })
  if (!result || result.code !== 0) {
    const error = new Error(result && result.message || "请求失败，请重试")
    error.code = result && result.code
    throw error
  }
  return result.data
}

function fitnessKey(id) {
  if (!/^[1-9]\d*$/.test(String(id))) throw new Error("无法识别当前账号")
  return "fitness:v1:" + (api.getRuntimeConfig ? api.getRuntimeConfig().apiBaseUrl + ":" : "") + id
}

function required(value, label) {
  if (!text(value)) throw new Error("请填写" + label)
  return text(value)
}

function number(value, label, min = 0, integer = false, max = Infinity) {
  const n = Number(value)
  if (!text(value) || !Number.isFinite(n) || n < min || n > max || (integer && !Number.isInteger(n))) {
    throw new Error("请检查" + label)
  }
  return n
}

function volume(mode, set) {
  if (mode === "timed" || mode === "assisted") return 0
  return (Number(set.weight_kg) || 0) * (Number(set.reps) || 0) * (mode === "per_side" ? 2 : 1)
}

function totals(exercises, plan) {
  let kg = 0, count = 0, pending = 0
  exercises.forEach(ex => ex.sets.forEach(set => {
    if (!plan && !set.done) pending++
    else {
      count++
      kg += volume(ex.mode, set)
    }
  }))
  return { kg: round(kg), count, pending }
}

function serializeExercises(exercises, plan) {
  const result = []
  exercises.forEach(ex => {
    const timed = ex.mode === "timed"
    const sets = ex.sets.filter(s => plan || s.done).map(s => {
      const set = {
        weight_kg: (timed || ex.mode === "bodyweight") && !text(s.weight_kg) ? 0 : number(s.weight_kg, "重量"),
        reps: timed && !text(s.reps) ? 0 : number(s.reps, "每组次数", timed ? 0 : 1, true)
      }
      if (timed || text(s.seconds)) set.seconds = number(s.seconds, "训练秒数", timed ? 1 : 0, true)
      if (text(s.rest_seconds)) set.rest_seconds = number(s.rest_seconds, "休息秒数", 0, true)
      if (text(s.rpe)) set.rpe = number(s.rpe, "用力程度（1–10）", 1, false, 10)
      if (text(s.note)) set.note = text(s.note)
      return set
    })
    if (!sets.length) {
      if (plan) throw new Error("每个动作至少添加一组")
      return
    }
    const item = { name: required(ex.name, "动作名称"), mode: ex.mode, sets }
    if (text(ex.equipment)) item.equipment = text(ex.equipment)
    result.push(item)
  })
  if (exercises.length && !result.length) throw new Error("请至少完成一组")
  return result
}

function editable(items, done) {
  return items.map(ex => ({
    name: ex.name, mode: ex.mode, equipment: ex.equipment || "",
    sets: ex.sets.map(set => ({ ...set, done, expanded: false }))
  }))
}

function chartData(rows, date, days) {
  if (!rows.length) return {}
  const weights = rows.map(m => Number(m.weight_kg))
  const low = Math.min(...weights), high = Math.max(...weights)
  const start = shift(date, 1 - days)
  return {
    low, high, start, change: round(weights[weights.length - 1] - weights[0]),
    bars: rows.map((row, i) => ({
      date: row.date, daily: row.source === "daily",
      x: 100 * (Date.parse(row.date) - Date.parse(start)) / dayMs / (days - 1),
      height: high === low ? 55 : 12 + (weights[i] - low) * 88 / (high - low)
    }))
  }
}

// Keep different loading conventions separate even when the exercise names match.
function records(items) {
  const best = new Map()
  items.forEach(w => w.exercises.forEach(ex => {
    const key = JSON.stringify([ex.name, ex.mode, ex.equipment || ""])
    const pr = best.get(key) || { key, name: ex.name, mode: ex.mode, equipment: ex.equipment || "", kg: 0, reps: 0, seconds: 0, volume: 0 }
    ex.sets.forEach(s => {
      if (ex.mode !== "assisted" && ex.mode !== "timed") pr.kg = Math.max(pr.kg, s.weight_kg)
      if (ex.mode !== "timed") pr.reps = Math.max(pr.reps, s.reps)
      pr.seconds = Math.max(pr.seconds, s.seconds || 0)
      pr.volume = Math.max(pr.volume, round(volume(ex.mode, s)))
    })
    best.set(key, pr)
  }))
  return Array.from(best.values())
}

function listPath(start, end, exercise, page) {
  return "workouts?start_date=" + start + "&end_date=" + end +
    (exercise ? "&exercise=" + encodeURIComponent(exercise) : "") + "&page=" + page + "&page_size=50"
}

Page({
  data: {
    tabs: ["训练", "体重与能量", "历史"], tab: 0, screen: "home",
    modeIndexes: Object.keys(modes).reduce((index, key, i) => ({ ...index, [key]: i }), {}),
    weekdays, modes, types, modeNames: Object.values(modes), typeNames: Object.values(types),
    groups: ["全部", "收藏", ...new Set(library.map(ex => ex.group))],
    date: "", today: "", days: 30, ranges: [7, 30, 90, 365],
    overview: null, plans: [], week: [], dayPlans: [], chart: {}, rows: [],
    loading: false, error: "", busy: false, form: "", fields: {},
    checkingMeals: false, mealError: "", mealsChanged: false, fromDaily: false,
    draft: null, favorites: [], localWarning: "", elapsed: "0:00", rest: "", edit: null, plan: false,
    query: "", group: "全部", choices: [], custom: { name: "", mode: "total", equipment: "" },
    filter: {}, history: [], total: 0, summary: null, prs: [], showPR: false,
    searching: false, searchError: "", expanded: -1, applied: null
  },

  onLoad(options = {}) {
    this.localSession = {}
    const now = today()
    const stamp = Date.parse(options.date + "T00:00:00Z")
    const date = Number.isFinite(stamp) && iso(stamp) === options.date && options.date <= now ? options.date : now
    this.setData({ today: now, date, filter: { start: shift(date, -29), end: date, exercise: "" } })
  },
  onShow() {
    this.setData({ today: today(), tomorrow: shift(today(), 1) })
    if (this.data.form === "energy" && !this.data.busy) {
      this.runTimer()
      return this.refreshEnergy()
    }
    if (this.data.screen !== "home" || this.data.form) return this.runTimer()
    return this.refresh()
  },
  onHide() {
    clearTimeout(this.saveDelay)
    clearInterval(this.timer)
    this.persist()
  },
  onUnload() {
    clearTimeout(this.saveDelay)
    this.closed = true
    this.onHide()
  },
  async onPullDownRefresh() {
    try {
      if (this.data.screen === "home" && !this.data.form && !this.data.busy) await this.refresh()
    } finally { wx.stopPullDownRefresh() }
  },

  async refresh() {
    const token = this.refreshToken = {}
    const { date, days, tab } = this.data
    this.historyToken = {}
    this.setData({ loading: true, searching: false, error: "", form: "" })
    try {
      const [overview, plans, profile] = await Promise.all([
        request("overview?date=" + date + "&days=" + days),
        request("plans?date=" + date),
        api.getMineProfile()
      ])
      if (token !== this.refreshToken || this.closed) return
      if (profile.code !== 0) throw new Error(profile.message)
      this.restore(profile.data.user.id)
      const week = Array.from({ length: 7 }, (_, i) => {
        const key = shift(date, i - 6)
        return { key, day: Number(key.slice(-2)), label: weekdays[weekday(key) - 1], trained: overview.training_dates.includes(key) }
      })
      const rows = overview.measurements
      this.measurements = rows.slice().reverse()
      this.setData({
        overview, week, plans: plans.items, dayPlans: plans.items.filter(p => p.weekday === weekday(date)),
        rows: this.measurements.slice(0, 7), chart: chartData(rows, date, days),
        dailyOnly: rows.some(r => r.date === date && r.source === "daily"),
        goalWidth: overview.goal ? Math.max(0, Math.min(100, overview.goal.progress_pct)) : 0,
        loading: false
      })
      this.runTimer()
      if (tab === 2) await this.search()
    } catch (err) {
      if (token === this.refreshToken && !this.closed) {
        this.setData({ loading: false, overview: null, error: err.message || "加载失败" })
      }
    }
  },
  restore(id) {
    const key = fitnessKey(id)
    if (key === this.storageKey) return
    this.localSession = {}
    this.storageKey = key
    let saved = {}
    try { saved = wx.getStorageSync(key) || {} } catch (_) { this.setData({ localWarning: "无法读取本机草稿" }) }
    this.hasSavedLocal = !!(saved.draft || (saved.favorites && saved.favorites.length))
    this.sessions = []
    this.setData({ draft: saved.draft || null, favorites: saved.favorites || [], history: [], summary: null, prs: [] })
  },
  // Invalidate callbacks before any await, including during the initial page load.
  async clearLocalFitness() {
    clearTimeout(this.saveDelay)
    clearInterval(this.timer)
    this.localSession = {}
    this.refreshToken = this.historyToken = this.mealToken = null
    let key = this.storageKey
    this.storageKey = null
    this.hasSavedLocal = false
    this.sessions = []
    this.measurements = []
    this.setData({
      screen: "home", tab: 0, plan: false, edit: null, draft: null, favorites: [], rest: "",
      stats: null, choices: [], group: "全部", query: "", custom: { name: "", mode: "total", equipment: "" },
      form: "", fields: {}, checkingMeals: false, mealError: "", mealsChanged: false, fromDaily: false,
      overview: null, plans: [], dayPlans: [], week: [], chart: {}, rows: [], goalWidth: 0, dailyOnly: false,
      history: [], detail: null, applied: null, expanded: -1, summary: null, total: 0, prs: [], showPR: false,
      "filter.exercise": "", localWarning: "", busy: false, loading: false, searching: false, error: "", searchError: ""
    })
    if (!key) {
      const profile = await api.getMineProfile()
      if (profile.code !== 0) throw new Error("无法识别当前账号")
      key = fitnessKey(profile.data.user.id)
    }
    wx.removeStorageSync(key)
    return true
  },
  persist() {
    if (!this.storageKey) return
    const { draft, favorites } = this.data
    try {
      if (draft || favorites.length) wx.setStorageSync(this.storageKey, { draft, favorites })
      else if (this.hasSavedLocal) wx.removeStorageSync(this.storageKey)
      this.hasSavedLocal = !!(draft || favorites.length)
    } catch (_) {
      if (!this.closed) this.setData({ localWarning: "本机存储失败，离开前请保存训练" })
    }
  },
  switchTab(e) {
    const tab = Number(e.currentTarget.dataset.i)
    if (this.data.loading || this.data.busy || tab === this.data.tab) return
    this.setData({ tab, form: "" })
    top()
    if (tab === 2) return this.search()
  },
  changeDate(e) {
    const date = e.currentTarget.dataset.date || e.detail.value
    if (date > today() || this.data.busy) return
    this.setData({ date, today: today(), "filter.start": shift(date, -29), "filter.end": date })
    return this.refresh()
  },
  changeRange(e) {
    this.setData({ days: Number(e.currentTarget.dataset.days) })
    return this.refresh()
  },
  monitor() { wx.navigateTo({ url: "/pages/monitoring/index?date=" + this.data.date }) },
  moreRows() { this.setData({ rows: this.measurements.slice(0, this.data.rows.length + 20) }) },
  input(e) {
    const key = e.currentTarget.dataset.key
    this.setData({ [key]: e.detail.value })
  },
  openForm(e) {
    const { form, i, create } = e.currentTarget.dataset
    const { date, overview, rows } = this.data
    const row = i == null ? overview.measurements.find(r => r.date === date) : rows[i]
    let fields
    const fromDaily = form === "measurement" && row && row.source === "daily"
    if (form === "measurement") {
      if (fromDaily && !create) return tip("每日记录体重仅供查看")
      fields = fromDaily
        ? { date: row.date, weight_kg: row.weight_kg, height_cm: row.height_cm || overview.height_cm }
        : row || { date, height_cm: overview.height_cm }
    } else if (form === "goal") {
      fields = { start_kg: overview.weight_kg, target_date: shift(today(), 30), ...overview.goal }
    } else fields = overview.energy
    this.setData({ form, fields: copy(fields), fromDaily: !!fromDaily, checkingMeals: false, mealError: "", mealsChanged: false })
    top()
  },
  cancelForm() {
    this.mealToken = null
    this.setData({ form: "", fields: {}, checkingMeals: false, mealError: "" })
  },
  async refreshEnergy(conflict = false) {
    if (this.data.form !== "energy") return
    const token = this.mealToken = {}
    const { date, days } = this.data
    this.setData({ checkingMeals: true, mealError: "" })
    try {
      const { energy } = await request("overview?date=" + date + "&days=" + days)
      if (this.closed || token !== this.mealToken || this.data.form !== "energy") return
      if (typeof energy.meal_revision !== "string") throw new Error("未获取到餐食版本")
      const { fields, overview } = this.data
      const changed = conflict === true || fields.meal_revision !== energy.meal_revision
      const complete = !changed && !energy.missing_meal_calories &&
        (overview.energy.complete !== energy.complete ? energy.complete : fields.complete)
      this.setData({
        "overview.energy": energy, checkingMeals: false, mealsChanged: changed || this.data.mealsChanged,
        fields: { ...energy, baseline_kcal: fields.baseline_kcal, complete: !!complete }
      })
    } catch (err) {
      if (!this.closed && token === this.mealToken) {
        this.setData({ checkingMeals: false, mealError: err.message || "未能核对餐食", "fields.complete": false })
      }
    }
  },
  async write(path, method, body, after) {
    if (this.data.busy || !this.storageKey) return
    const session = this.localSession
    this.setData({ busy: true })
    try {
      await request(path, method, body)
      if (this.closed || session !== this.localSession) return
      if (after) after()
      this.setData({ form: "", screen: "home" })
      top()
      tip(method === "DELETE" ? "已删除" : "已保存")
      await this.refresh()
    } catch (err) {
      if (this.closed || session !== this.localSession) return
      if (path === "energy" && (err.statusCode === 409 || /^409(\d\d)?$/.test(err.code))) {
        this.setData({ "fields.complete": false, mealsChanged: true })
        await this.refreshEnergy(true)
      } else tip(err.message || "操作失败，请重试")
    } finally {
      if (!this.closed && session === this.localSession) this.setData({ busy: false })
    }
  },
  saveForm() {
    const { fields: f, form, date } = this.data
    try {
      if (form === "measurement") {
        const body = { date: f.date, weight_kg: number(f.weight_kg, "体重（20–300 kg）", 20, false, 300) }
        for (const k of ["height_cm", "waist_cm", "body_fat_pct"]) {
          if (text(f[k])) body[k] = number(f[k], "身体数据", 0.01, false, k === "body_fat_pct" ? 90 : Infinity)
          else if (f.source === "fitness" && k !== "height_cm") body[k] = null
        }
        return this.write("measurements", "PUT", body)
      }
      if (form === "goal") {
        const start_kg = number(f.start_kg, "起始体重", 0.01)
        const target_kg = number(f.target_kg, "目标体重", 0.01)
        if (start_kg === target_kg) return tip("目标和起始体重需不同")
        if (!f.target_date || f.target_date <= today()) return tip("目标日期需晚于今天")
        return this.write("goal", "PUT", { start_kg, target_kg, target_date: f.target_date })
      }
      if (form !== "energy" || this.data.checkingMeals || this.data.mealError) return
      if (typeof f.meal_revision !== "string") return this.refreshEnergy(true)
      if (f.complete && f.missing_meal_calories) return tip("请先补齐餐食热量")
      return this.write("energy", "PUT", {
        date, baseline_kcal: number(f.baseline_kcal, "不含训练的日消耗", 1),
        complete: !!f.complete, meal_revision: f.meal_revision
      })
    } catch (err) { tip(err.message) }
  },
  async removeBody(e) {
    const { goal, i } = e.currentTarget.dataset
    const row = this.data.rows[i]
    if (!goal && (!row || row.source !== "fitness")) return
    if (await confirm(goal ? "删除体重目标？" : "删除 " + row.date + " 的测量？", "删除后无法恢复。")) {
      return this.write(goal ? "goal" : "measurements/" + row.date, "DELETE")
    }
  },

  // A plan uses the same set editor, but never replaces a workout draft.
  openEditor(edit, plan = false) {
    this.setData({ edit, plan, screen: "editor" })
    this.syncEdit()
    this.runTimer()
    top()
  },
  start(e) {
    const { draft, overview, date, dayPlans } = this.data
    if (draft) return tip("请先继续或放弃草稿")
    const { i, type } = e.currentTarget.dataset
    const source = dayPlans[i]
    const intensity = type || "general"
    this.openEditor({
      name: source ? source.name : types[intensity], date, intensity,
      weight_kg: overview.weight_kg || "", duration_min: "", distance_km: "", note: "",
      exercises: editable(source ? source.exercises : [], false)
    })
  },
  resume() { if (this.data.draft) this.openEditor(copy(this.data.draft)) },
  leaveEditor() {
    if (this.data.busy) return
    this.setData({ screen: "home", edit: null, plan: false })
    this.persist()
    top()
  },
  clearDraft() {
    clearInterval(this.timer)
    this.setData({ draft: null, edit: null, screen: "home", rest: "" })
    this.persist()
  },
  async discard() {
    if (await confirm("放弃训练草稿？", "仅清除本机草稿，已保存的训练不受影响。")) this.clearDraft()
  },
  editPlan(e) {
    const { date, plans } = this.data
    if (date !== today()) return tip("请回到今天编辑计划")
    const i = e.currentTarget.dataset.i
    const source = plans[i]
    const free = weekdays.map((_, n) => n + 1).find(day => !plans.some(p => p.weekday === day))
    if (!source && !free) return tip("每周已排满，请编辑已有计划")
    this.openEditor({
      index: source ? Number(i) : -1, weekday: source ? source.weekday : plans.some(p => p.weekday === weekday(date)) ? free : weekday(date),
      name: source ? source.name : "", exercises: editable(source ? source.exercises : [], false)
    }, true)
  },
  async deletePlan(e) {
    if (this.data.date !== today()) return
    const i = Number(e.currentTarget.dataset.i)
    const items = this.data.plans.filter((_, j) => j !== i)
    if (await confirm("移除计划？", "从今天生效，已完成的训练不受影响。")) {
      return this.write("plans", "PUT", { items })
    }
  },
  syncEdit(changes = {}) {
    if (Object.keys(changes).length) this.setData(changes)
    const { edit, plan } = this.data
    this.setData({ stats: totals(edit.exercises, plan), isCardio: cardio(edit.intensity), typeIndex: Math.max(0, Object.keys(types).indexOf(edit.intensity)) })
    if (!plan) {
      if (Object.keys(changes).length && this.data.draft) {
        const patch = {}
        Object.keys(changes).forEach(key => { patch[key.replace(/^edit\./, "draft.")] = changes[key] })
        this.setData(patch)
      } else this.setData({ draft: copy(edit) })
      clearTimeout(this.saveDelay)
      const session = this.localSession
      this.saveDelay = setTimeout(() => {
        if (!this.closed && session === this.localSession) this.persist()
      }, 350)
    }
  },
  editInput(e) {
    const { i, j, key } = e.currentTarget.dataset
    let value = e.detail.value
    let path = "edit."
    if (i != null) path += "exercises[" + i + "]."
    if (j != null) path += "sets[" + j + "]."
    if (key === "weekday") value = Number(value) + 1
    if (key === "mode") value = Object.keys(modes)[value]
    if (key === "intensity") {
      value = Object.keys(types)[value]
      if (this.data.edit.name === types[this.data.edit.intensity]) return this.syncEdit({ "edit.name": types[value], "edit.intensity": value })
    }
    this.syncEdit({ [path + key]: value })
  },
  openLibrary() {
    this.setData({ screen: "library", query: "", group: "全部", custom: { name: "", mode: "total", equipment: "" } })
    this.filterLibrary()
    top()
  },
  closeLibrary() { this.setData({ screen: "editor" }); top() },
  filterLibrary(e) {
    if (e) {
      const { group } = e.currentTarget.dataset
      this.setData(group ? { group } : { query: e.detail.value })
    }
    const { group, query, favorites } = this.data
    const choices = (group === "收藏" ? favorites : library).filter(ex =>
      (group === "全部" || group === "收藏" || ex.group === group) &&
      (ex.name + (ex.equipment || "")).toLowerCase().includes(text(query).toLowerCase())
    ).map(ex => ({ ...ex, favorite: favorites.some(f => f.name === ex.name && f.mode === ex.mode) }))
    this.setData({ choices })
  },
  customMode(e) { this.setData({ "custom.mode": Object.keys(modes)[e.detail.value] }) },
  favorite(e) {
    const { i, from } = e.currentTarget.dataset
    const { favorites, choices, edit } = this.data
    const ex = from === "edit" ? edit.exercises[i] : choices[i]
    const name = text(ex.name)
    if (!name) return tip("请填写动作名称")
    const list = favorites.filter(f => f.name !== name || f.mode !== ex.mode)
    const added = list.length === favorites.length
    if (added) list.unshift({ name, mode: ex.mode, equipment: text(ex.equipment), group: ex.group || "自定义" })
    this.setData({ favorites: list })
    this.persist()
    this.filterLibrary()
    tip(added ? "已收藏" : "已取消收藏")
  },
  addExercise(e) {
    const { i } = e.currentTarget.dataset
    const { choices, custom, edit } = this.data
    const ex = i == null ? custom : choices[i]
    if (!text(ex.name)) return tip("请填写动作名称")
    const item = {
      name: text(ex.name), equipment: text(ex.equipment), mode: ex.mode,
      sets: [{ weight_kg: ex.mode === "bodyweight" ? 0 : "", reps: "", seconds: "", rest_seconds: 60, done: false }]
    }
    this.syncEdit({ "edit.exercises": edit.exercises.concat(item) })
    if (i == null) this.closeLibrary()
    else tip("已加入 · " + item.name)
  },
  async exerciseAction(e) {
    const { i, j, action } = e.currentTarget.dataset
    const { edit, plan } = this.data
    const path = "edit.exercises[" + i + "].sets"
    const sets = edit.exercises[i].sets
    if (action === "remove") {
      if (await confirm("移除动作？", "该动作下的所有组将一同移除。")) {
        this.syncEdit({ "edit.exercises": edit.exercises.filter((_, n) => n !== Number(i)) })
      }
    } else if (action === "add") {
      const last = sets[sets.length - 1]
      this.syncEdit({ [path]: sets.concat({ ...last, done: false, note: "", expanded: false }) })
    } else if (action === "delete") {
      if (sets.length === 1) return tip("最后一组请移除动作")
      this.syncEdit({ [path]: sets.filter((_, n) => n !== Number(j)) })
    } else if (action === "details") {
      this.syncEdit({ [path + "[" + j + "].expanded"]: !sets[j].expanded })
    } else if (!plan) {
      const done = !sets[j].done
      if (done) {
        try { serializeExercises([{ ...edit.exercises[i], sets: [{ ...sets[j], done }] }], false) }
        catch (err) { return tip(err.message) }
      }
      this.syncEdit({ [path + "[" + j + "].done"]: done })
      if (done && Number(sets[j].rest_seconds) > 0 && !edit.id) this.startRest(Number(sets[j].rest_seconds))
    }
  },
  startRest(seconds) {
    this.syncEdit({ "edit.restUntil": seconds ? Date.now() + seconds * 1000 : 0 })
    this.runTimer()
  },
  restAction(e) { this.startRest(Number(e.currentTarget.dataset.seconds)) },
  elapsedMs(edit) {
    return (edit.elapsedMs || 0) + (edit.runningSince ? Math.max(0, Date.now() - edit.runningSince) : 0)
  },
  sessionClock(e) {
    const { edit, plan, busy } = this.data
    if (!edit || plan || busy) return
    const fill = e.currentTarget.dataset.action === "apply"
    const ms = this.elapsedMs(edit)
    if (fill && !ms) return tip("请先开始计时")
    if (fill && ms > 86400000) return tip("已超过一天，请手动填写时长")
    const patch = {
      "edit.elapsedMs": ms,
      "edit.runningSince": fill || edit.runningSince ? 0 : Date.now()
    }
    if (fill) patch["edit.duration_min"] = Math.max(1, Math.round(ms / 60000))
    this.syncEdit(patch)
    this.runTimer()
  },
  runTimer() {
    clearInterval(this.timer)
    const active = !this.data.plan && this.data.edit
    const running = active && active.runningSince
    const session = this.localSession
    let end = this.data.draft && this.data.draft.restUntil
    const tick = () => {
      if (session !== this.localSession || this.closed) return
      const seconds = Math.max(0, Math.ceil(((end || 0) - Date.now()) / 1000))
      this.setData({ rest: seconds ? Math.floor(seconds / 60) + ":" + String(seconds % 60).padStart(2, "0") : "" })
      if (active) {
        const time = Math.floor(this.elapsedMs(active) / 1000)
        this.setData({ elapsed: Math.floor(time / 60) + ":" + String(time % 60).padStart(2, "0") })
      }
      if (!seconds) {
        if (!running) clearInterval(this.timer)
        if (end && this.data.draft) {
          end = 0
          this.setData({ "draft.restUntil": 0 })
          if (!this.data.plan && this.data.edit) this.setData({ "edit.restUntil": 0 })
          tip("组间休息结束")
        }
      }
    }
    if (running || end > Date.now()) this.timer = setInterval(tick, 1000)
    tick()
  },
  async saveEdit() {
    const { edit, plan, stats, plans, date } = this.data
    try {
      const name = required(edit.name, plan ? "计划名称" : "训练名称")
      const exercises = serializeExercises(edit.exercises, plan)
      if (plan) {
        if (date !== today()) return tip("请刷新今天的计划")
        if (plans.some((p, i) => i !== edit.index && p.weekday === edit.weekday)) {
          return tip("这一天已有计划，请直接编辑")
        }
        const items = plans.slice()
        items[edit.index < 0 ? items.length : edit.index] = { weekday: edit.weekday, name, exercises }
        return this.write("plans", "PUT", { items }, () => this.setData({ edit: null, plan: false }))
      }
      if (!exercises.length && !cardio(edit.intensity)) return tip("请添加动作并完成组次")
      if (!edit.date || edit.date > today()) return tip("请选择有效训练日期")
      const body = {
        date: edit.date, name, intensity: edit.intensity, exercises,
        weight_kg: number(edit.weight_kg, "体重（20–300 kg）", 20, false, 300),
        duration_min: number(edit.duration_min, "时长（1–1440 分钟）", 1, true, 1440)
      }
      if (text(edit.distance_km)) body.distance_km = number(edit.distance_km, "距离", 0)
      if (text(edit.note)) body.note = text(edit.note)
      if (stats.pending && !await confirm("仅保存已完成组？", "还有 " + stats.pending + " 组未勾选，保存后将丢弃。")) return
      return this.write(edit.id ? "workouts/" + edit.id : "workouts", edit.id ? "PUT" : "POST", body, () => {
        this.clearDraft()
        const moved = edit.date !== this.data.date
        this.setData({ date: edit.date })
        if (moved && this.data.tab !== 2) {
          this.setData({ "filter.start": shift(edit.date, -29), "filter.end": edit.date })
        }
      })
    } catch (err) { tip(err.message) }
  },

  dayHistory() {
    const date = this.data.date
    this.setData({ tab: 2, filter: { start: date, end: date, exercise: "" } })
    top()
    return this.search()
  },
  clearFilter() {
    const end = this.data.date
    this.setData({ filter: { start: shift(end, -29), end, exercise: "" } })
    return this.search()
  },
  async search() {
    const { start, end, exercise } = this.data.filter
    if (end < start || end > today() || shift(start, 365) < end) return tip("日期范围应为 1–366 天")
    const applied = { start, end, exercise: text(exercise) }
    this.historyToken = {}
    this.sessions = []
    this.setData({ applied, detail: null, history: [], total: 0, summary: null, expanded: -1, prs: [], showPR: false })
    return this.fetchPage(1)
  },
  async fetchPage(page) {
    const token = this.historyToken
    const { start, end, exercise } = this.data.applied
    this.setData({ searching: true, searchError: "" })
    try {
      const data = await request(listPath(start, end, exercise, page))
      if (token !== this.historyToken || this.closed) return
      // Pass only the expanded session's set list across the view bridge.
      this.sessions.push(...data.items)
      const history = this.data.history.concat(data.items.map(({ exercises, ...summary }) => summary))
      this.setData({ history, total: data.total, summary: data.summary, prs: records(this.sessions), page })
    } catch (err) {
      if (token === this.historyToken && !this.closed) this.setData({ searchError: err.message || "读取失败" })
    } finally {
      if (token === this.historyToken && !this.closed) this.setData({ searching: false })
    }
  },
  moreHistory() {
    if (!this.data.searching) return this.fetchPage(this.data.history.length ? this.data.page + 1 : 1)
  },
  togglePR() { this.setData({ showPR: !this.data.showPR }) },
  expand(e) {
    const i = Number(e.currentTarget.dataset.i)
    const expanded = this.data.expanded === i ? -1 : i
    this.setData({ expanded, detail: expanded < 0 ? null : this.sessions[i].exercises })
  },
  async useHistory(e) {
    if (this.data.busy) return
    const session = this.localSession
    const { i, action } = e.currentTarget.dataset
    let item = this.sessions[i]
    if (action === "delete") {
      if (this.data.draft && this.data.draft.id === item.id) return tip("请先处理该训练的草稿")
      if (await confirm("删除整次训练？", item.date + " · " + item.name + " 的所有动作都会删除，无法恢复。")) {
        return this.write("workouts/" + item.id, "DELETE")
      }
      return
    }
    if (this.data.draft) return tip("请先在训练页处理草稿")
    this.setData({ busy: true })
    try {
      // Filtered results omit unrelated exercises. Never PUT that partial list.
      if (this.data.applied.exercise) {
        let page = 1, full
        do {
          const result = await request(listPath(item.date, item.date, "", page))
          if (session !== this.localSession || this.closed) return
          full = result.items.find(w => w.id === item.id)
          if (full || page * 50 >= result.total) break
          page++
        } while (!this.closed)
        if (!full) throw new Error("训练已变更，请重新查询")
        item = full
      }
      if (this.closed) return
      const editing = action === "edit"
      const { name, intensity, distance_km, note } = item
      this.openEditor({
        name, intensity, id: editing ? item.id : null, date: editing ? item.date : today(),
        weight_kg: editing ? item.weight_kg : this.data.overview.weight_kg || "",
        duration_min: editing ? item.duration_min : "", distance_km: editing && distance_km != null ? distance_km : "",
        note: editing ? note || "" : "", exercises: editable(item.exercises, editing)
      })
    } catch (err) { tip(err.message) }
    finally { if (!this.closed) this.setData({ busy: false }) }
  }
})
