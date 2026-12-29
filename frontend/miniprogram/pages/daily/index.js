const fullWeekText = ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"]
const monthWeekdays = ["一", "二", "三", "四", "五", "六", "日"]
const api = require("../../services/api")
const mealEditor = require("./meal")
const mealTypes = ["breakfast", "lunch", "dinner", "extra"]
const nutrients = [
  { key: "calories", label: "热量", unit: "kcal" },
  { key: "sugar", label: "总糖", unit: "g" },
  { key: "fat", label: "脂肪", unit: "g" },
  { key: "salt", label: "盐", unit: "g" },
  { key: "carbs_g", label: "碳水化合物", unit: "g" },
  { key: "protein_g", label: "蛋白质", unit: "g" },
  { key: "fiber_g", label: "膳食纤维", unit: "g" }
]
const echarts = require("../../ec-canvas/echarts")


function chinaDay() {
  return new Date(Date.now() + 8 * 3600000).toISOString().slice(0, 10)
}

function calendarGrid(month, marks = {}) {
  const first = parseDateText(month + "-01")
  const offset = (first.getDay() + 6) % 7
  return Array.from({ length: 42 }, (_, i) => {
    const d = new Date(first.getFullYear(), first.getMonth(), i - offset + 1)
    const date = formatDate(d)
    const mark = marks[date] || {}
    return { date, day: d.getDate(), outside: date.slice(0, 7) !== month,
      isToday: date === chinaDay(), muted: !!mark.has_alert, hasRecord: !!mark.has_record,
      label: mark.has_alert ? "提醒" : mark.has_record ? "已记" : date === chinaDay() ? "今天" : "" }
  })
}

const reportLabels = { uploaded: "待识别", recognizing: "识别中", extracting: "提取中",
  review_pending: "待核对", completed: "已确认", failed: "识别失败", rejected: "已退回" }

function pad(value) {
  return String(value).padStart(2, "0")
}

function formatDate(date) {
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

function parseDateText(dateText) {
  const [year, month, day] = dateText.split("-").map(Number)
  return new Date(year, month - 1, day)
}

function getCalendarMeta(dateText) {
  const date = parseDateText(dateText)
  return {
    title: `${date.getMonth() + 1}月${date.getDate()}日  ${fullWeekText[date.getDay()]}`,
    lunar: dateText === chinaDay() ? "今天 · 北京时间" : "查看其他日期"
  }
}

function formatFileSize(size) {
  if (!size) {
    return "大小未知"
  }

  if (size < 1024 * 1024) {
    return `${Math.max(1, Math.round(size / 1024))} KB`
  }

  return `${(size / 1024 / 1024).toFixed(1)} MB`
}

function getVitalStatus(label, value) {
  if (value === "-") return { text: "未记录", warn: false }
  const numberValue = Number(value)

  if (label === "收缩压" && numberValue >= 140) return { text: "偏高", warn: true }
  if (label === "收缩压" && numberValue >= 130) return { text: "关注", warn: true }
  if (label === "舒张压" && numberValue >= 90) return { text: "偏高", warn: true }
  if (label === "舒张压" && numberValue >= 85) return { text: "关注", warn: true }
  if (label === "空腹血糖" && numberValue >= 6.1) return { text: "预警", warn: true }
  if (label === "餐后血糖" && numberValue >= 7.8) return { text: "关注", warn: true }

  return { text: "已记录", warn: false }
}

function mapVitals(vitals = {}) {
  const rows = [
    { label: "收缩压", value: vitals.systolic_pressure || "-", unit: "mmHg" },
    { label: "舒张压", value: vitals.diastolic_pressure || "-", unit: "mmHg" },
    { label: "空腹血糖", value: vitals.fasting_glucose || "-", unit: "mmol/L" },
    { label: "餐后血糖", value: vitals.postprandial_glucose || "-", unit: "mmol/L" }
  ]

  return rows.map((item) => {
    const status = getVitalStatus(item.label, item.value)
    return {
      ...item,
      status: status.text,
      warn: status.warn
    }
  })
}

function mapForms(vitals = {}) {
  return [
    { label: "晨间血压", value: `${vitals.systolic_pressure || "-"}/${vitals.diastolic_pressure || "-"}`, unit: "mmHg", placeholder: "输入血压" },
    { label: "空腹血糖", value: vitals.fasting_glucose || "-", unit: "mmol/L", placeholder: "输入血糖" },
    { label: "餐后血糖", value: vitals.postprandial_glucose || "-", unit: "mmol/L", placeholder: "输入血糖" },
    { label: "今日体重", value: vitals.weight_kg || "-", unit: "kg", placeholder: "输入体重" }
  ]
}

// Keep manual zero distinct from missing data, including in individual meal summaries.
function nutrient(foods, key) {
  let sum = 0, known = 0
  for (const food of foods) {
    const raw = food?.[key]
    if (typeof raw !== "number" && !(typeof raw === "string" && raw.trim())) continue
    const value = Number(raw)
    if (!Number.isFinite(value) || value < 0) continue
    sum += value
    known++
  }
  if (!known) return { value: "待补", complete: false }
  const complete = known === foods.length
  const unit = key === "calories" ? "kcal" : "g"
  const amount = sum > 0 && sum < 0.0001 ? "<0.0001" : Number(sum.toFixed(4))
  return { sum, complete, value: `${complete ? "" : "已知小计 "}${amount} ${unit}` }
}

function nutritionPatch(meals = []) {
  const foods = []
  for (const meal of meals) {
    if (meal.foods?.length) foods.push(...meal.foods)
    else foods.push(null)
  }
  const rows = nutrients.map(({ key, label }) => {
    const { complete, value } = nutrient(foods, key)
    const estimated = foods.some(food => food?.estimate?.filled?.includes(key) && food[key] != null)
    return { label, value, complete, estimated }
  })
  return { "records.nutrition": rows.slice(0, 4), "records.macros": rows.slice(4) }
}

// Treat inconsistent historical snapshots as unresolved, preserving explicit entries.
function historyFood(raw) {
  if (!raw || typeof raw !== "object" || Array.isArray(raw)) return { name: "", amount: "" }
  const food = { ...raw }
  if (food.name != null && typeof food.name !== "string") food.name = ""
  if (food.amount != null && typeof food.amount !== "string") food.amount = ""
  const info = food.estimate
  if (!info) return food
  const filled = Array.isArray(info.filled) ? info.filled : [info.filled]
  const missing = Array.isArray(info.missing) ? info.missing : []
  const uncertain = info.method === "fuzzy" || info.status === "ambiguous"
  const manual = food.manual_only === true || info.status === "manual" || info.method === "manual"
  const hasAmount = !!food.amount?.trim() && Number.isFinite(info.grams) && info.grams > 0
  const trusted = !manual && info.status === "matched" && hasAmount &&
    ["exact", "alias", "selected"].includes(info.method) && (info.method !== "selected" || !!food.food_id)
  const valid = []
  for (const { key } of nutrients) {
    if (!filled.includes(key)) continue
    if (trusted && Number.isFinite(food[key]) && food[key] >= 0 && !missing.includes(key)) valid.push(key)
    else delete food[key]
  }
  if (trusted) {
    food.estimate = { ...info, filled: filled.filter(key => valid.includes(key)) }
    return food
  }
  const needsAmount = info.status === "need_amount" || (info.status === "matched" && !hasAmount)
  const status = manual ? "manual" : uncertain ? "ambiguous" : needsAmount ? "need_amount" : "unknown"
  if (status !== "need_amount") delete food.food_id
  food.estimate = { status, method: manual ? "manual" : uncertain ? "fuzzy" : "none",
    filled: [], grams: null, message: info.message || "" }
  return food
}

function barHeight(raw, scale) {
  if (typeof raw !== "number" && !(typeof raw === "string" && raw.trim())) return null
  const value = Number(raw)
  return Number.isFinite(value) && value >= 0 ? Math.round(value * scale) : null
}

function foodHistory(food, index) {
  const info = food.estimate
  const estimated = nutrients.filter(n => info?.filled?.includes(n.key)).map(n => n.label)
  const status = { ambiguous: "未选定", unknown: "未匹配", need_amount: "份量待补", manual: "手动" }
  return {
    index, title: [food.name, food.amount].filter(Boolean).join(" · ") || "明细待补",
    badge: estimated.length ? "含估算" : status[info?.status] || "已记录",
    note: [info?.label, info?.source, info?.grams != null && `${info.grams} g`, info?.portion_note,
      estimated.length && `估算项：${estimated.join("、")}`, info?.message].filter(Boolean).join(" · ")
  }
}

function mapMeals(meals = []) {
  return meals.map((meal) => {
    const foods = meal.foods || []
    const totals = nutrients.map(({ key, label }) => ({ label, value: nutrient(foods, key).value }))
    const [calories, sugar, , salt] = totals
    return {
      id: meal.id,
      mealType: meal.meal_type,
      firstFood: foods[0] || {}, otherFoods: foods.slice(1),
      name: meal.meal_name,
      history: foods.map(foodHistory), totals,
      calories: calories.value === "待补" ? "热量待补" : calories.value,
      sugar: sugar.value, salt: salt.value
    }
  })
}

function textList(values) {
  return Array.isArray(values) ? values.filter(v => typeof v === "string" && v.trim()).map(v => v.trim()) : []
}

function mapPredictions(predictions) {
  const value = v => v == null || v === "" ? "—" : String(v)
  return (Array.isArray(predictions) ? predictions : []).filter(p => p?.date).slice(0, 1).map(item => ({
    date: item.date,
    bp: `${value(item.systolic_pressure)}/${value(item.diastolic_pressure)}`,
    glucose: value(item.fasting_glucose), post: value(item.postprandial_glucose)
  }))
}

function predictionMetrics(metrics) {
  const labels = { systolic_pressure: "收缩压", diastolic_pressure: "舒张压",
    fasting_glucose: "空腹血糖", postprandial_glucose: "餐后血糖" }
  const methods = { last: "最近一次实测", damped_trend:"阻尼趋势", weekday:"同星期均值", weighted_mean: "加权均值", ewma: "指数加权均值", linear_trend: "线性趋势",
    linear_regression: "线性回归", last_value: "最近一次实测", median: "中位数" }
  return Object.keys(labels).filter(key => metrics?.[key]).map(key => {
    const metric = metrics[key]
    const unit = key.endsWith("glucose") ? "mmol/L" : "mmHg"
    const mae = metric.validation_mae
    const reason = { stale: "测量时间较早", insufficient_data: "样本不足" }[metric.status]
    const method = methods[metric.method] || metric.method
    const detail = [reason || method, metric.sample_count != null && `${metric.sample_count} 天实测`,
      Number.isFinite(mae) && `验证平均绝对误差 ${mae} ${unit}`].filter(Boolean).join(" · ")
    return { label: labels[key], detail: detail || "暂无方法说明" }
  })
}

const indicatorStates = ["unknown", "normal", "high", "low", "abnormal"]
const indicatorLabels = ["待核对", "正常", "偏高", "偏低", "异常"]

function mapIndicators(indicators = []) {
  return indicators.map((item, index) => {
    const statusIndex = Math.max(0, indicatorStates.indexOf(item.status || item.result_status))
    return {
      id: item.id ?? index, name: item.indicator_name || "", indicatorCode: item.indicator_code || "",
      value: item.value == null ? "" : String(item.value), unit: item.unit || "", range: item.reference_range || "",
      statusIndex, status: indicatorStates[statusIndex], riskLevel: item.risk_level || "low", result: indicatorLabels[statusIndex]
    }
  })
}

function indicatorPatch(items) {
  return { "records.reports": items, pendingIndicators: items.filter(item => item.status === "unknown").length }
}

function reportProgress(data) {
  const patch = {}
  if (Number.isFinite(data.progress)) {
    const progress = Math.max(0, Math.min(100, Math.round(data.progress)))
    patch["records.ocrProgress"] = progress
    patch["records.ocrProgressStyle"] = `width: ${progress}%;`
  }
  if (data.status) {
    patch["records.selectedReport.status"] = reportLabels[data.status] || data.status
    patch["records.selectedReport.state"] = data.status
  }
  if (data.message || data.summary) patch["records.selectedReport.preview"] = data.message || data.summary
  if (Array.isArray(data.extraction_notes)) patch["records.extractionNotes"] = textList(data.extraction_notes)
  return patch
}

function shortDate(dateText) {
  const [, month, day] = dateText.split("-")
  return `${Number(month)}/${Number(day)}`
}

function trendOption(points) {
  return {
    animation: true,
    color: ["#0f766e", "#38bdf8", "#f59e0b"],
    tooltip: { trigger: "axis" },
    legend: { top: 4, data: ["收缩压", "舒张压", "空腹血糖", "餐后血糖"], textStyle: { color: "#475569", fontSize: 10 } },
    grid: { left: 42, right: 42, top: 44, bottom: 34 },
    xAxis: {
      type: "category",
      boundaryGap: false,
      data: points.map((item) => shortDate(item.date)),
      axisLabel: { color: "#64748b", fontSize: 9, interval: points.length > 7 ? 4 : 0 },
      axisLine: { lineStyle: { color: "#cbd5e1" } }
    },
    yAxis: [
      { type: "value", name: "mmHg", scale: true, axisLabel: { color: "#64748b", fontSize: 9 }, splitLine: { lineStyle: { color: "#eef2f7" } } },
      { type: "value", name: "mmol/L", scale: true, axisLabel: { color: "#64748b", fontSize: 9 }, splitLine: { show: false } }
    ],
    series: [
      { name: "收缩压", type: "line", smooth: false, symbolSize: 5, data: points.map((item) => item.systolic_pressure) },
      { name: "舒张压", type: "line", smooth: false, symbolSize: 5, data: points.map((item) => item.diastolic_pressure) },
      { name: "空腹血糖", type: "line", yAxisIndex: 1, smooth: false, symbolSize: 5, data: points.map((item) => item.fasting_glucose) },
      { name: "餐后血糖", type: "line", yAxisIndex: 1, symbolSize: 5, data: points.map(item => item.postprandial_glucose) }
    ]
  }
}

let todayText = chinaDay()
const calendarMeta = getCalendarMeta(todayText)
const emptyVitals = () => ({ systolic_pressure: "", diastolic_pressure: "", fasting_glucose: "", postprandial_glucose: "", weight_kg: "" })

function initialDailyData() {
  return {
    planForm:{calories:"",protein_g:"",salt:""},planOptions:[],planBusy:false,planOpen:false,planDraft:null,planError:"",
    compareLabels:["空腹血糖","餐后血糖","收缩压","舒张压"], compareIndex:0,
      compareData:null, comparing:false, compareError:"",
      consentState: "checking",
    currentRecordId: null,
    canCreateRecord: false,
    isCreatingRecord: false,
    ec: { lazyLoad: true },
    chartReady: false,
    trendLoading: true,
    trendError: "",
    trendRange: "7d",
    trendPoints: [],
    reportEditMode: false,
    isSavingReport: false,
    reportStatusOptions: indicatorLabels, pendingIndicators: 0, loadingReport: false,
    uploadingReport: false, reportError: "", canPreviewReport: false,
    currentReportDetail: null,
    isBackendConnected: false,
    selectedDate: todayText,
    calendarTitle: calendarMeta.title,
    calendarLunar: calendarMeta.lunar,
    monthLabel: "", todayText, taskDirty: false, savingTasks: false, loadingRecord: true, recordError: "",
    showCalendarModal: false,
    activePanel: "overview",
    completionRate: 0,
    isSavingVitals: false,
    isSavingNote: false,
    moodOptions: ["平稳", "愉快", "疲惫", "焦虑", "不适"],
    noteForm: {
      mood: "平稳",
      note: ""
    },
    showMealForm: false, savingMeal: false, nutrients,
    mealTypeNames: ["早餐", "午餐", "晚餐", "加餐"],
    vitalForm: {
      systolic_pressure: "",
      diastolic_pressure: "",
      fasting_glucose: "",
      postprandial_glucose: "",
      weight_kg: ""
    },
    mealForm: { foods: [] },
    monthWeekdays, monthCalendar: [], monthSummary: [],
    predictionNote: "正在读取预测数据",
    panels: [
      { key: "overview", name: "概览" },
      { key: "diet", name: "饮食" },
      { key: "trend", name: "趋势" },
      { key: "report", name: "报告" }
    ],
    records: {
      vitals: [], meals: [], tasks: [], reports: [], summaryCards: [], nutrition: [], macros: [],
      uploadOptionsVisible: false,
      hasReportFile: false,
      isRecognizing: false,
      ocrProgress: 0,
      ocrProgressStyle: "width: 0%;",
      selectedReport: {
        name: "暂未选择报告图片",
        type: "图片",
        size: "-",
        source: "待选择",
        status: "未上传",
        confidence: "待计算",
        preview: "点击上传框选择报告图片或直接拍照"
      },
      uploadHistory: [], predictionList: [], predictionMetrics: [], nutritionInsights: [], extractionNotes: [], alerts: []
    }
  }
}

Page({
  data: initialDailyData(),
  openMonitoring() {
    const date = this.data.selectedDate
    wx.navigateTo({url: "/pages/monitoring/index?date=" + (date > chinaDay() ? chinaDay() : date)})
  },
  onLoad() {
    this.firstLoad = true
    this.unsubscribeConsent = api.onConsentLost(() => this.clearHealthView())
  },
  clearHealthView() {
    this.consentCheck = null
    this.clearFoodTasks()
    clearTimeout(this.midnightTimer)
    clearTimeout(this.ocrTimer)
    this.disposeChart()
    for (const seq of ["recordSequence", "mealSeq", "calendarSeq", "planSeq", "compareSeq", "forecastSeq", "trendRequestSequence", "reportSeq"]) {
      this[seq] = (this[seq] || 0) + 1
    }
    this.originalIndicators = null
    this.historySeq = (this.historySeq || 0)+1
    this.summarySeq=(this.summarySeq||0)+1
    this.setData({summaryDay:null,recipes:[],showRecipes:false,mealText:"",serving:""})
    this.reportFile = null
    this.ocrRun = null
    this.noteDirty = false
    this.firstLoad = true
    this.setData({ ...initialDailyData(), consentState: "revoked", mealStatus: "" })
  },
  async onShow() {
    clearTimeout(this.midnightTimer)
    const check = this.consentCheck = {}
    this.setData({ consentState: "checking" })
    try {
      const response = await api.getConsents()
      if (this.consentCheck !== check) return
      if (response.code !== 0 || typeof response.data?.required_complete !== "boolean") throw new Error()
      if (!response.data.required_complete) return api.requireConsent()
    } catch (_) {
      if (this.consentCheck === check) this.setData({ consentState: "error" })
      return
    }
    this.setData({ consentState: "ready" }, () => {
      if (this.consentCheck === check && this.data.activePanel === "trend") this.initTrendChart()
    })
    if (this.firstLoad) {
      this.firstLoad = false
      this.refreshDay()
      this.loadReportHistory()
    }
    clearInterval(this.reminderTimer)
    this.reminderTimer=setInterval(()=>{if(this.data.selectedDate===chinaDay())this.loadSummary(chinaDay())},60000)
    this.loadSummary(this.data.selectedDate)
    const resume = this.refreshCalendarOnShow && this.data.todayText === chinaDay()
    this.refreshCalendarOnShow = false
    this.checkDay()
    this.data.mealForm.foods.forEach((row, i) => {
      if (row.pending) this.resolveFood(i)
    })
    // Calendar marks may change elsewhere. Preserve drafts on a verified return.
    if (resume) return this.loadCalendarMarks(this.data.showCalendarModal && this.calendarMonth || this.data.selectedDate)
  },
  checkDay() {
    if (this.data.todayText !== chinaDay()) {
      if (this.data.savingTasks || this.data.isCreatingRecord || this.data.isSavingVitals || this.data.savingMeal) {
        this.midnightTimer = setTimeout(() => this.checkDay(), 500)
        return
      }
      if (this.noteDirty || this.data.isSavingNote || this.data.showMealForm) {
        // Keep the draft attached to its original record across Beijing midnight.
        todayText = chinaDay()
        this.setData({ todayText, calendarLunar: getCalendarMeta(this.data.selectedDate).lunar })
        this.loadCalendarMarks(this.data.selectedDate)
      } else {
        this.refreshDay()
      }
    }
    const delay = 86400000 - (Date.now() + 8 * 3600000) % 86400000
    this.midnightTimer = setTimeout(() => this.checkDay(), delay + 100)
  },
  onHide() {
    clearInterval(this.reminderTimer)
    this.consentCheck = null
    this.refreshCalendarOnShow = true
    clearTimeout(this.midnightTimer)
    this.clearFoodTasks()
    this.disposeChart()
    this.setData({ consentState: "checking", chartReady: false })
  },
  disposeChart() {
    this.chartInit = null
    const chart = this.trendChart
    this.trendChart = null
    if (chart) chart.dispose()
  },
  refreshDay() {
    todayText = chinaDay()
    this.setData({ todayText, showCalendarModal: false, taskDirty: false })
    this.applySelectedDate(todayText)
    this.loadTrendData()
    this.loadPredictionData()
  },
  onReady() {
    this.initTrendChart()
  },
  initTrendChart() {
    const { consentState, activePanel, trendPoints, trendLoading, trendError } = this.data
    if (this.disposed || consentState !== "ready" || activePanel !== "trend" || this.trendChart ||
        this.chartInit || trendLoading || trendError || !trendPoints.length) return
    const component = this.selectComponent("#vitals-trend-chart")
    if (!component) return
    const request = this.chartInit = {}
    component.init((canvas, width, height, dpr) => {
      // The selector callback can arrive after switching panels or tabs.
      if (this.chartInit !== request) return
      this.chartInit = null
      if (!canvas || !width || !height) return
      this.trendChart = echarts.init(canvas, null, { width, height, devicePixelRatio: dpr })
      canvas.setChart(this.trendChart)
      this.setData({ chartReady: true })
      this.renderTrendChart()
      return this.trendChart
    })
  },
  renderTrendChart() {
    if (this.trendChart) this.trendChart.setOption(trendOption(this.data.trendPoints), true)
  },
  async loadSummary(date) {
    const seq=this.summarySeq=(this.summarySeq||0)+1
    if(this.data.summaryDay?.date!==date)this.setData({summaryDay:null})
    if (!api.request || date>chinaDay()) return
    try {
      const r=await api.request("/daily-records/summary?date="+date)
      if (seq!==this.summarySeq || this.data.selectedDate!==date || this.data.consentState!=="ready") return
      if(r.code===0){
        const alerts=r.data.alerts||[]
        this.setData({summaryDay:r.data,...(this.data.currentRecordId?{"records.alerts":alerts.map(a=>({
          id:a.id,title:a.title,content:a.description||a.content,riskLevel:a.risk_level,isRead:a.is_read
        }))}:{})})
        if(date===chinaDay() && (r.data.notify||r.data.due&&this.data.completionRate<100)){
          const key=date+":"+r.data.notify+":"+r.data.due
          if(key!==this.lastTip){this.lastTip=key;wx.showToast({title:r.data.notify?"有未读健康提醒":"记得完成今日打卡",icon:"none"})}
        }
      }
    } catch (_) { if(seq===this.summarySeq) this.setData({summaryDay:{error:true}}) }
  },
  inspectEvent(e) {
    const id=e.currentTarget.dataset.id
    if(!id || this.data.reportEditMode || this.data.records.isRecognizing) return
    this.setData({activePanel:"report"})
    this.loadReportDetail(id)
  },
  loadDailyRecord(date) {
    this.loadSummary(date)
    const sequence = this.recordSequence = (this.recordSequence || 0) + 1
    this.setData({ recipes:[],showRecipes:false,loadingRecord: true, recordError: "" })
    const requestTask = date === todayText ? api.getTodayRecord() : api.getDailyRecord(date)
    return requestTask.then(response => {
      if (sequence !== this.recordSequence) return
      if (response.code === 40401) { this.loadCalendarMarks(date); return this.applyNoRecord(date) }
      if (response.code !== 0) throw new Error(response.message)
      this.applyDailyPayload(response.data)
      this.loadCalendarMarks(date)
    }).catch(error => {
      if (sequence !== this.recordSequence) return
      this.applyNoRecord(date)
      this.setData({ recordError: error.message || "读取失败", canCreateRecord: false, isBackendConnected: false })
    }).finally(() => {
      if (sequence === this.recordSequence) this.setData({ loadingRecord: false })
    })
  },
  retryRecord() { this.loadDailyRecord(this.data.selectedDate) },
  applyDailyPayload(payload) {
    const record = payload.record || {}
    if (record.id !== this.data.currentRecordId) {
      this.noteDirty = false
      this.cancelMealEdit()
    }
    const vitals = payload.vitals || {}
    this.untouchedDemo = new Set(vitals.demo_fields || [])
    const tasks = payload.tasks || []
    const alerts = payload.alerts || []
    const date = record.record_date || this.data.selectedDate
    const meta = getCalendarMeta(date)
    const pressure = vitals.systolic_pressure && vitals.diastolic_pressure ? `${vitals.systolic_pressure}/${vitals.diastolic_pressure}` : "-"

    this.setData({
      currentRecordId: record.id || null,
      canCreateRecord: false,
      isBackendConnected: true,
      selectedDate: date,
      calendarTitle: meta.title,
      calendarLunar: meta.lunar || "暂无农历信息",
      completionRate: record.completion_rate || 0,
      taskDirty: false, demoMetrics: !!(vitals.demo_fields || []).length,
      noteForm: this.noteDirty ? this.data.noteForm : {
        mood: record.mood || "平稳",
        note: record.note || ""
      },
      "records.bloodPressure": pressure,
      "records.fastingGlucose": vitals.fasting_glucose || "-",
      "records.postMealGlucose": vitals.postprandial_glucose || "-",
      "records.weight": vitals.weight_kg || "-",
      "records.vitals": mapVitals(vitals),
      "records.forms": mapForms(vitals),
      vitalForm: {
        systolic_pressure: String(vitals.systolic_pressure || ""),
        diastolic_pressure: String(vitals.diastolic_pressure || ""),
        fasting_glucose: String(vitals.fasting_glucose || ""),
        postprandial_glucose: String(vitals.postprandial_glucose || ""),
        weight_kg: String(vitals.weight_kg || "")
      },
      "records.meals": [],
      "records.nutritionInsights": textList(payload.nutrition?.insights),
      ...nutritionPatch(),
      "records.tasks": tasks.map((task) => ({
        id: task.id,
        name: task.task_name,
        done: task.is_done
      })),
      "records.summaryCards": [
        { title: "记录进度", desc: `已完成 ${tasks.filter(item => item.is_done).length} / ${tasks.length} 项待办，已填写 ${mapVitals(vitals).filter(v => v.value !== "-").length} / 4 项血压血糖指标。` },
        { title: "记录提示", desc: record.summary || "缺失的测量值会保留为空。提醒和估算仅供记录参考，不能替代医疗判断。" }
      ],
      "records.alerts": alerts.length ? alerts.map((alert) => ({
        id: alert.id,
        title: alert.title || "健康提醒",
        content: alert.description || alert.content || alert.title,
        riskLevel: alert.risk_level || alert.level || "low",
        isRead: Boolean(alert.is_read)
      })) : [{ id: "empty", title: "暂无异常", content: "今日暂无异常提醒。", riskLevel: "low", isRead: true }]
    })

    if (record.id) {
      this.loadMeals(record.id)
    }
  },
  applyNoRecord(date) {
    this.cancelMealEdit()
    this.noteDirty = false
    const meta = getCalendarMeta(date)
    this.setData({
      selectedDate: date,
      calendarTitle: meta.title,
      calendarLunar: meta.lunar || "暂无农历信息",
      completionRate: 0,
      currentRecordId: null,
      canCreateRecord: date <= todayText, vitalForm: emptyVitals(), "records.summaryCards": [],
      noteForm: { mood: "平稳", note: "" },
      "records.vitals": mapVitals({}),
      "records.forms": mapForms({}),
      "records.meals": [],
      "records.nutritionInsights": [],
      ...nutritionPatch(),
      "records.tasks": [],
      "records.alerts": [{ id: "no-record", title: "暂无记录", content: "这一天还没有记录，历史日期不会自动套用最新待办模板。", riskLevel: "low", isRead: true }]
    })
  },
  loadMeals(recordId, afterWrite = false) {
    if(afterWrite)this.loadSummary(this.data.selectedDate)
    const seq = this.mealSeq = (this.mealSeq || 0) + 1
    if (afterWrite) this.setData({ "records.nutritionInsights": [] })
    this.setData({ "records.nutrition": [], "records.macros": [], "records.meals": [], mealStatus: "正在读取饮食记录…" })
    return api.getMeals(recordId).then((response) => {
      if (seq !== this.mealSeq || recordId !== this.data.currentRecordId) return
      if (response.code !== 0 || !Array.isArray(response.data?.meals)) throw new Error("饮食读取失败")

      const meals = response.data.meals.map(meal => ({
        ...meal, foods: Array.isArray(meal?.foods) ? meal.foods.map(historyFood) : []
      }))
      const insights = response.data.nutrition?.insights ?? response.data.summary?.insights
      this.setData({
        mealStatus: "",
        "records.meals": mapMeals(meals),
        ...nutritionPatch(meals)
      })
      if (Array.isArray(insights)) return this.setData({ "records.nutritionInsights": textList(insights) })
      if (afterWrite && api.getDailyRecord) {
        // Refresh advice without replacing unsaved notes, vitals or tasks.
        return api.getDailyRecord(this.data.selectedDate).then(fresh => {
          if (seq === this.mealSeq && fresh.code === 0 && fresh.data?.record?.id === this.data.currentRecordId) {
            this.setData({ "records.nutritionInsights": textList(fresh.data.nutrition?.insights) })
          }
        }).catch(() => {})
      }
    }).catch(() => {
      if (seq !== this.mealSeq || recordId !== this.data.currentRecordId) return
      this.setData({ mealStatus: "饮食读取失败" })
      wx.showToast({ title: "饮食读取失败", icon: "none" })
    })
  },
  loadCalendarMarks(date) {
    const month = date.slice(0, 7)
    if (this.calendarMonth !== month) {
      this.setData({ monthLabel: month.replace("-", "年") + "月", monthCalendar: calendarGrid(month) })
    }
    this.calendarMonth = month
    const seq = this.calendarSeq = (this.calendarSeq || 0) + 1
    return api.getCalendarMarks(month).then(response => {
      if (seq !== this.calendarSeq) return
      if (response.code !== 0) throw new Error(response.message)
      const marks = {}
      let streak = 0, longest = 0
      const days = response.data.days
      let previous = 0
      days.forEach(day => {
        marks[day.date] = day
        const dayNum = Number(day.date.slice(-2))
        streak = day.has_record ? (dayNum === previous + 1 ? streak + 1 : 1) : 0
        previous = dayNum
        longest = Math.max(streak, longest)
      })
      const updates = { monthCalendar: calendarGrid(month, marks) }
      if (this.data.selectedDate.slice(0, 7) === month) updates.monthSummary = [
        { label: "当月记录", value: days.filter(d => d.has_record).length + "天" },
        { label: "最长连续", value: longest + "天" },
        { label: "提醒天数", value: days.filter(d => d.has_alert).length + "天" }
      ]
      this.setData(updates)
    }).catch(() => {
      if (seq === this.calendarSeq) wx.showToast({ title: "日历标记读取失败", icon: "none" })
    })
  },
  moveMonth(event) {
    const date = parseDateText(this.calendarMonth + "-01")
    date.setMonth(date.getMonth() + Number(event.currentTarget.dataset.step))
    this.loadCalendarMarks(formatDate(date))
  },
  backToday() { this.applySelectedDate(chinaDay()) },
  loadTrendData(range = this.data.trendRange) {
    const requestSequence = (this.trendRequestSequence || 0) + 1
    this.trendRequestSequence = requestSequence
    this.disposeChart()
    this.setData({ trendRange: range, chartReady: false, trendLoading: true, trendError: "", trendPoints: [], "records.trendBars": [] })
    api.getVitalsTrend(range).then((response) => {
      if (requestSequence !== this.trendRequestSequence) return
      if (response.code !== 0) throw new Error(response.message || "趋势数据加载失败")

      const points = Array.isArray(response.data && response.data.points) ? response.data.points : []

      const bars = points.map(item => ({
        day: item.date === todayText ? "今日" : shortDate(item.date),
        bp: barHeight(item.systolic_pressure, 0.8),
        sugar: barHeight(item.fasting_glucose, 16)
      }))
      const hasBars = bars.some(b => b.bp !== null || b.sugar !== null)
      const hasOther = points.some(p => p.diastolic_pressure || p.postprandial_glucose)
      this.setData({
        trendRange: range, trendPoints: hasBars || hasOther ? points : [],
        "records.trendBars": bars, "records.hasTrendBars": hasBars
      })
    }).catch((error) => {
      if (requestSequence !== this.trendRequestSequence) return
      this.setData({ trendPoints: [], trendError: error.message || "趋势数据加载失败" })
    }).finally(() => {
      if (requestSequence === this.trendRequestSequence) this.setData({ trendLoading: false }, () => this.initTrendChart())
    })
  },
  retryTrendData() {
    this.loadTrendData(this.data.trendRange)
  },
  switchTrendRange(event) {
    const range = event.currentTarget.dataset.range
    if (range === this.data.trendRange) return
    this.loadTrendData(range)
  },
  changeCompare(e) {
    this.compareSeq=(this.compareSeq||0)+1
    this.setData({compareIndex:Number(e.detail.value), compareData:null, compareError:"", comparing:false})
  },
  async compareNext() {
    if(this.data.comparing)return
    const seq=this.compareSeq=(this.compareSeq||0)+1
    const field=["fasting_glucose","postprandial_glucose","systolic_pressure","diastolic_pressure"][this.data.compareIndex]
    this.setData({comparing:true,compareData:null,compareError:"",compareUnit:field.endsWith("glucose")?"mmol/L":"mmHg"})
    try {
      const r=await api.request("/predictions/compare?field="+field,{timeout:45000})
      if(r.code!==0)throw Error(r.message)
      if(this.compareSeq===seq)this.setData({compareData:r.data})
    }catch(e){if(this.compareSeq===seq)this.setData({compareError:e.message||"暂时无法比较，请重试"})}
    finally{if(this.compareSeq===seq)this.setData({comparing:false})}
  },
  loadPredictionData() {
    this.compareSeq=(this.compareSeq||0)+1
    this.setData({compareData:null,compareError:"",comparing:false})
    const seq = this.forecastSeq = (this.forecastSeq || 0) + 1
    return api.getVitalsPrediction(1).then(response => {
      if (seq !== this.forecastSeq) return
      if (response.code !== 0) throw new Error(response.message)
      const data = response.data
      this.setData({
        predictionNote: data.explanation || "根据近期实测记录估算，不能替代实测。",
        "records.predictionList": mapPredictions(data.predictions),
        "records.predictionMetrics": predictionMetrics(data.metrics)
      })
    }).catch(() => {
      if (seq === this.forecastSeq) this.setData({ predictionNote: "无法获取估计，请稍后重试", "records.predictionList": [], "records.predictionMetrics": [] })
    })
  },
  setExamDate(e){this.setData({examDate:e.detail.value})},
  filterReports(e) {
    this.setData({ [e.currentTarget.dataset.key]: e.detail.value || "" })
    this.loadReportHistory()
  },
  loadOlderReports() { return this.loadReportHistory(this.data.reportPage + 1) },
  viewOriginal() {
    const id = this.data.records.selectedReport.reportId
    const fail = () => wx.showToast({title:"无法打开原件",icon:"none"})
    const pdf = this.data.records.selectedReport.type === "PDF"
    wx.downloadFile({url: api.getRuntimeConfig().apiBaseUrl + "/reports/"+id+"/original",
      header:{Authorization:"Bearer "+wx.getStorageSync("access_token")},fail,
      success: r => {
        if (r.statusCode !== 200) return fail()
        if (pdf) wx.openDocument({filePath:r.tempFilePath,fileType:"pdf",fail})
        else wx.previewImage({urls:[r.tempFilePath],fail})
      }})
  },
  loadReportHistory(page=1) {
    const seq = this.historySeq = (this.historySeq || 0)+1
    return api.getReportHistory(page, this.data.reportKeyword, this.data.reportDay).then((response) => {
      if (seq !== this.historySeq) return
      if (response.code !== 0) return

      this.setData({
        reportPage:page, hasMoreReports:page * response.data.page_size < response.data.total,
        "records.uploadHistory": (page===1 ? [] : this.data.records.uploadHistory).concat(response.data.items.map((item) => ({
          id: item.id,
          name: item.file_name,
          type: item.file_name.endsWith(".pdf") ? "PDF" : "图片",
          time: item.report_date,
          status: reportLabels[item.status] || item.status
        })))
      })

      if (response.data.items[0] && !this.data.records.hasReportFile && !this.data.reportEditMode) {
        this.loadReportDetail(response.data.items[0].id)
      }
    }).catch(() => wx.showToast({ title: "报告历史读取失败", icon: "none" }))
  },
  openReportDetail(event) {
    if (this.data.records.isRecognizing || this.data.isSavingReport || this.data.uploadingReport || this.data.reportEditMode) return
    const reportId = Number(event.currentTarget.dataset.id)
    this.loadReportDetail(reportId)
  },
  loadReportDetail(reportId) {
    const seq = this.reportSeq = (this.reportSeq || 0) + 1
    return Promise.all([api.getReportDetail(reportId), api.getReportIndicators(reportId)]).then(([detailResponse, indicatorResponse]) => {
      if (detailResponse.code !== 0 || indicatorResponse.code !== 0) throw new Error("报告详情加载失败")
      if (seq !== this.reportSeq) return
      const detail = detailResponse.data
      this.setData({
        currentReportDetail: detail,
        ...reportProgress(detail),
        reportEditMode: false,
        "records.hasReportFile": true,
        "records.selectedReport.reportId": reportId,
        "records.selectedReport.name": detail.file_name,
        "records.selectedReport.type": detail.file_type === "pdf" ? "PDF" : "图片",
        "records.selectedReport.source": "历史报告",
        "records.selectedReport.status": reportLabels[detail.status] || detail.status,
        "records.selectedReport.state": detail.status,
        "records.selectedReport.size": detail.report_date,
        "records.ocrProgress": detail.progress, "records.ocrProgressStyle": "width: " + detail.progress + "%;",
        "records.selectedReport.confidence": detail.confidence == null ? "待计算" : `${Math.round(detail.confidence * 100)}%`,
        "records.selectedReport.preview": detail.summary || "暂无报告摘要",
        ...indicatorPatch(mapIndicators(indicatorResponse.data))
      })
    }).catch((error) => wx.showToast({ title: error.message, icon: "none" }))
  },
  toggleReportEdit() {
    if (this.data.reportEditMode) {
      this.setData({ reportEditMode: false, ...indicatorPatch(this.originalIndicators) })
      return
    }
    this.originalIndicators = this.data.records.reports.map(i => ({ ...i }))
    this.setData({ reportEditMode: true })
    if (!this.originalIndicators.length) this.addIndicator()
  },
  addIndicator() {
    const item = { name: "", value: "", range: "", unit: "", status: "", result: "请选择" }
    this.setData({ "records.reports": this.data.records.reports.concat(item) })
  },
  removeIndicator(event) {
    this.setData({ "records.reports": this.data.records.reports.filter((_, i) => i !== Number(event.currentTarget.dataset.index)) })
  },
  editReportIndicator(event) {
    const index = Number(event.currentTarget.dataset.index)
    const field = event.currentTarget.dataset.field
    const rows = this.data.records.reports.map((r,i)=>i!==index ? r : {
      ...r, [field]:event.detail.value, indicatorCode:field==="name"?"":r.indicatorCode,
      status:"unknown", statusIndex:0, result:indicatorLabels[0], riskLevel:"low"
    })
    this.setData(indicatorPatch(rows))
  },
  changeReportStatus(event) {
    const index = Number(event.currentTarget.dataset.index)
    const optionIndex = Number(event.detail.value)
    const status = indicatorStates[optionIndex]
    if (!status) return
    this.setData(indicatorPatch(this.data.records.reports.map((item,i) =>
      i === index ? { ...item, status, statusIndex: optionIndex, result: indicatorLabels[optionIndex] } : item)))
  },
  saveReportCorrections() {
    const reportId = this.data.records.selectedReport.reportId
    if (!reportId || this.data.isSavingReport) return
    const items = this.data.records.reports.map((item) => ({
      indicator_name: item.name,
      indicator_code: item.indicatorCode,
      value: item.value,
      unit: item.unit,
      reference_range: item.range,
      status: item.status,
      risk_level: item.status === "normal" ? "low" : item.riskLevel === "high" ? "high" : "medium"
    }))
    if (!items.length || items.some(i => !i.indicator_name || !i.value)) return wx.showToast({ title: "请补全指标和状态", icon: "none" })
    this.setData({ isSavingReport: true })
    return api.updateReportIndicators(reportId, items).then((response) => {
      if (response.code !== 0) throw new Error(response.message)
      this.setData({ reportEditMode: false, "records.reports": mapIndicators(response.data), "records.selectedReport.state": "review_pending" })
      this.loadReportHistory()
      return this.loadReportDetail(reportId).then(() => {
        wx.showToast({ title: "指标纠正已保存", icon: "success" })
      })
    }).catch((error) => wx.showToast({ title: error.message || "保存失败", icon: "none" }))
      .finally(() => this.setData({ isSavingReport: false }))
  },
  confirmCurrentReport() {
    const reportId = this.data.records.selectedReport.reportId
    if (!reportId || !this.data.records.reports.length) {
      wx.showToast({ title: "暂无可确认指标", icon: "none" })
      return
    }
    if (this.data.records.reports.some(i => i.status === "unknown")) return wx.showToast({title: "请先核对结果状态", icon: "none"})
    return api.confirmReport(reportId, "用户已核对报告指标").then((response) => {
      if (response.code !== 0) throw new Error(response.message)
      this.setData({ currentReportDetail: response.data, "records.selectedReport.status": "已确认", "records.selectedReport.state": "completed", "records.selectedReport.preview": response.data.summary })
      this.loadReportHistory()
      this.loadSummary(this.data.selectedDate)
      this.loadCalendarMarks(this.data.selectedDate)
      wx.showToast({ title: "报告已确认", icon: "success" })
    }).catch((error) => wx.showToast({ title: error.message || "确认失败", icon: "none" }))
  },
  deleteCurrentReport() {
    const reportId = this.data.records.selectedReport.reportId
    if (!reportId) return
    wx.showModal({ title: "删除报告", content: "报告文件和识别指标将一并删除，是否继续？", success: ({ confirm }) => {
      if (!confirm) return
      api.deleteReport(reportId).then((response) => {
        if (response.code !== 0) throw new Error(response.message)
        this.setData({
          currentReportDetail: null, "records.ocrProgress": 0, "records.ocrProgressStyle": "width: 0%;",
          reportEditMode: false,
          "records.hasReportFile": false,
          "records.reports": [],
          "records.extractionNotes": [], pendingIndicators: 0,
          "records.selectedReport": { name: "暂未选择报告图片", type: "图片", size: "-", source: "待选择", status: "未上传", confidence: "待计算", preview: "点击上传框选择报告图片或直接拍照" }
        })
        this.loadReportHistory()
        this.loadSummary(this.data.selectedDate)
        this.loadCalendarMarks(this.data.selectedDate)
        wx.showToast({ title: "报告已删除", icon: "success" })
      }).catch((error) => wx.showToast({ title: error.message || "删除失败", icon: "none" }))
    } })
  },
  selectDate(event) {
    const { date } = event.currentTarget.dataset
    this.applySelectedDate(date)
  },
  selectMonthDate(event) {
    const { date } = event.currentTarget.dataset
    this.applySelectedDate(date)
    this.setData({
      showCalendarModal: false
    })
  },
  applySelectedDate(date) {
    if (this.data.savingTasks || this.data.isCreatingRecord || this.data.isSavingVitals || this.data.savingMeal) return
    if (this.data.taskDirty) {
      wx.showModal({ title: "尚未保存待办", content: "切换日期将放弃本次待办修改。", confirmText: "放弃修改",
        success: ({ confirm }) => { if (confirm) { this.setData({ taskDirty: false }); this.applySelectedDate(date) } } })
      return
    }
    if (this.data.showMealForm && this.data.mealForm.foods.some(row => row.name || row.amount || Object.values(row.manual).some(Boolean))) {
      wx.showModal({ title: "餐食尚未保存", content: "切换日期将放弃正在编辑的餐食。", confirmText: "放弃修改",
        success: ({ confirm }) => { if (confirm) { this.cancelMealEdit(); this.applySelectedDate(date) } } })
      return
    }
    const meta = getCalendarMeta(date)
    this.cancelMealEdit()
    this.planSeq=(this.planSeq||0)+1
    this.setData({planOpen:false,planBusy:false,planDraft:null,selectedDate: date, mealText:"", serving:"", recipes:[], showRecipes:false, showCalendarModal: false, calendarTitle: meta.title,
      calendarLunar: meta.lunar, completionRate: 0, currentRecordId: null,
      vitalForm: emptyVitals(), "records.meals": [], "records.nutrition": [], "records.macros": [], "records.nutritionInsights": [], monthSummary: [] })
    this.loadDailyRecord(date)
  },
  createSelectedRecord() {
    if (!this.data.canCreateRecord || this.data.isCreatingRecord) return
    wx.showModal({
      title: "开始补录",
      content: `创建 ${this.data.selectedDate} 的健康记录，并使用当天有效的待办模板。`,
      success: ({ confirm }) => {
        if (!confirm) return
        this.setData({ isCreatingRecord: true })
        api.createDailyRecord(this.data.selectedDate).then((response) => {
          if (response.code !== 0) throw new Error(response.message)
          this.applyDailyPayload(response.data)
          this.loadCalendarMarks(this.data.selectedDate)
          wx.showToast({ title: "记录已创建", icon: "success" })
        }).catch((error) => wx.showToast({ title: error.message || "创建失败", icon: "none" }))
          .finally(() => this.setData({ isCreatingRecord: false }))
      }
    })
  },
  openCalendarModal() {
    this.loadCalendarMarks(this.data.selectedDate)
    this.setData({
      showCalendarModal: true
    })
  },
  closeCalendarModal() {
    this.setData({
      showCalendarModal: false
    })
  },
  noop() {},
  switchPanel(event) {
    const nextPanel = event.currentTarget.dataset.panel
    if (nextPanel === this.data.activePanel) return

    this.disposeChart()

    this.setData({
      activePanel: nextPanel,
      chartReady: false
    }, () => {
      if (nextPanel !== "trend") return
      wx.nextTick(() => this.initTrendChart())
    })
  },
  editVital(event) {
    const field = event.currentTarget.dataset.field
    this.untouchedDemo?.delete(field)
    this.setData({ [`vitalForm.${field}`]: event.detail.value })
  },
  saveVitals() {
    if (!this.data.currentRecordId || this.data.isSavingVitals) return
    const form = this.data.vitalForm
    const payload = {}
    for (const field of Object.keys(form)) {
      if (String(form[field]).trim() === "" || this.untouchedDemo?.has(field)) continue
      const value = Number(form[field])
      if (!Number.isFinite(value)) return wx.showToast({ title: "请填写有效数字", icon: "none" })
      payload[field] = value
    }
    if (!Object.keys(payload).length) return wx.showToast({ title: "请至少填写一项", icon: "none" })
    if (this.data.taskDirty) return wx.showToast({ title: "请先保存待办", icon: "none" })
    this.setData({ isSavingVitals: true })
    api.updateVitals(this.data.currentRecordId, payload).then((response) => {
      if (response.code !== 0) throw new Error(response.message)
      wx.showToast({ title: "今日指标已保存", icon: "success" })
      this.loadDailyRecord(this.data.selectedDate)
      this.loadTrendData()
      this.loadPredictionData()
    }).catch((error) => {
      wx.showToast({ title: error.message || "保存失败", icon: "none" })
    }).finally(() => this.setData({ isSavingVitals: false }))
  },
  chooseMood(event) {
    this.noteDirty = true
    this.setData({ "noteForm.mood": this.data.moodOptions[Number(event.detail.value)] })
  },
  editDailyNote(event) {
    this.noteDirty = true
    this.setData({ "noteForm.note": event.detail.value })
  },
  saveDailyNote() {
    if (!this.data.currentRecordId || this.data.isSavingNote) return
    if (this.data.noteForm.note.length > 500) {
      wx.showToast({ title: "备注不能超过500字", icon: "none" })
      return
    }
    this.setData({ isSavingNote: true })
    const recordId = this.data.currentRecordId
    const submitted = { ...this.data.noteForm }
    api.updateDailyRecord(recordId, submitted).then((response) => {
      if (response.code !== 0) throw new Error(response.message)
      const { note, mood } = this.data.noteForm
      if (recordId === this.data.currentRecordId && note === submitted.note && mood === submitted.mood) this.noteDirty = false
      wx.showToast({ title: "状态与备注已保存", icon: "success" })
    }).catch((error) => wx.showToast({ title: error.message || "保存失败", icon: "none" }))
      .finally(() => this.setData({ isSavingNote: false }))
  },
  markAlertRead(event) {
    const index = Number(event.currentTarget.dataset.index)
    const alert = this.data.records.alerts[index]
    if (!alert || alert.isRead || typeof alert.id !== "number") return
    api.markAlertRead(alert.id).then((response) => {
      if (response.code !== 0) throw new Error(response.message)
      if (this.data.records.alerts[index]?.id !== alert.id) return
      this.setData({ [`records.alerts[${index}].isRead`]: true })
      wx.showToast({ title: "已标记为已读", icon: "success" })
    }).catch((error) => wx.showToast({ title: error.message || "操作失败", icon: "none" }))
  },
  async receiveMeal(draft){
    if(this.data.showMealForm || this.noteDirty || this.data.taskDirty)return wx.showToast({title:"先保存当前编辑",icon:"none"})
    if(this.data.selectedDate!==chinaDay()||!this.data.currentRecordId){
      this.setData({selectedDate:chinaDay()})
      await this.loadDailyRecord(chinaDay())
    }
    if(this.data.currentRecordId && this.data.selectedDate===chinaDay()){
      this.setData({activePanel:"diet"})
      this.useDraft(draft)
    }
  },
  async openPlanner(){
    const open=!this.data.planOpen
    this.setData({planOpen:open,planError:"",planDraft:null})
    if(!open||this.data.planOptions.length)return
    const seq=this.planSeq=(this.planSeq||0)+1
    this.setData({planBusy:true})
    try{
      const r=await api.request("/nutrition/optimize")
      if(r.code!==0)throw Error(r.message)
      if(seq===this.planSeq)this.setData({planOptions:r.data.map(f=>({...f,selected:false}))})
    }catch(e){if(seq===this.planSeq)this.setData({planError:e.message||"无法读取食材，请关闭后重试"})}
    finally{if(seq===this.planSeq)this.setData({planBusy:false})}
  },
  toggleIngredient(e){
    if(this.data.planBusy)return
    const i=Number(e.currentTarget.dataset.i)
    this.setData({["planOptions["+i+"].selected"]:!this.data.planOptions[i].selected,planDraft:null,planError:""})
  },
  targetInput(e){
    this.setData({["planForm."+e.currentTarget.dataset.key]:e.detail.value,planDraft:null,planError:""})
  },
  async solveMeal(){
    if(this.data.planBusy)return
    const form=this.data.planForm
    const foods=this.data.planOptions.filter(f=>f.selected).map(f=>f.id)
    if(foods.length<2||Object.values(form).some(x=>!String(x).trim()||!Number.isFinite(Number(x)))){
      this.setData({planError:"请选择至少两种食物并填好三个目标。"});return
    }
    const seq=this.planSeq=(this.planSeq||0)+1
    this.setData({planBusy:true,planError:"",planDraft:null})
    try{
      const r=await api.request("/nutrition/optimize",{method:"POST",data:{foods,calories:Number(form.calories),protein_g:Number(form.protein_g),salt:Number(form.salt)}})
      if(r.code!==0)throw Error(r.message)
      if(seq===this.planSeq)this.setData({planDraft:r.data})
    }catch(e){if(seq===this.planSeq)this.setData({planError:e.message||"无法配餐，请重试"})}
    finally{if(seq===this.planSeq)this.setData({planBusy:false})}
  },
  acceptPlan(){
    if(!this.data.planDraft||this.data.showMealForm)return
    this.useDraft(this.data.planDraft)
    this.setData({planOpen:false,planDraft:null})
  },
  mealTextInput(e){this.setData({mealText:e.detail.value})},
  useDraft(draft){
    if(!draft?.foods?.length || this.data.showMealForm) return
    this.openMealForm({mealType:draft.meal_type||"extra",firstFood:draft.foods[0],otherFoods:draft.foods.slice(1)})
  },
  async parseMeal(){
    const date=this.data.selectedDate
    try{
      const r=await api.request("/nutrition/parse",{method:"POST",data:{text:this.data.mealText}})
      if(r.code!==0)throw new Error(r.message)
      if(date===this.data.selectedDate)this.useDraft(r.data)
    }catch(e){wx.showToast({title:e.message||"解析失败",icon:"none"})}
  },
  servingInput(e){this.setData({serving:e.detail.value})},
  scanLabel(){
    const serving=this.data.serving||""
    const date=this.data.selectedDate
    wx.chooseMedia({mediaType:["image"],count:1,success:async r=>{
      wx.showLoading({title:"读取营养标示",mask:true})
      try{
        const res=await api.upload("/nutrition/label",r.tempFiles[0].tempFilePath,{serving})
        if(res.code!==0)throw new Error(res.message)
        if(date===this.data.selectedDate){
          this.useDraft({foods:[res.data.food]})
          wx.showModal({title:"核对营养数据",content:"已按 "+res.data.food.amount+" 换算，请核对原包装单位并修改食品名。之后手填营养项不会随重量自动调整。",showCancel:false})
        }
      }catch(e){wx.showModal({title:"请核对标签",content:e.message||"识别失败",showCancel:false})}
      finally{wx.hideLoading()}
    }})
  },
  async loadRecipes(){
    const date=this.data.selectedDate
    try{
      const r=await api.request("/nutrition/templates?date="+date)
      if(r.code!==0) throw new Error(r.message)
      if(date!==this.data.selectedDate || this.data.consentState!=="ready") return
      const recipes=[...r.data.templates.map(t=>({...t,saved:true})),...r.data.recent.map(t=>({...t,name:(t.yesterday?"昨天":t.date)+" "+t.meal_name}))]
      this.setData({recipes:recipes.map(t=>({...t,label:t.foods.map(f=>f.name).join("、")})),showRecipes:true})
    }catch(e){wx.showToast({title:e.message||"读取失败",icon:"none"})}
  },
  reuseMeal(e){this.useDraft(this.data.recipes[e.currentTarget.dataset.index]);this.setData({showRecipes:false})},
  forgetRecipe(e){
    const id=e.currentTarget.dataset.id
    wx.showModal({title:"移除这份收藏？",success:async r=>{
      if(r.confirm)try{const res=await api.request("/nutrition/templates?id="+id,{method:"DELETE"});if(res.code!==0)throw Error(res.message);this.loadRecipes()}catch(e){wx.showToast({title:"移除失败",icon:"none"})}
    }})
  },
  favoriteMeal(e){
    const id=e.currentTarget.dataset.id
    wx.showModal({title:"收藏为菜谱或套餐",editable:true,placeholderText:"输入名称",success:async r=>{
      if(!r.confirm)return
      try{
        const ret=await api.request("/nutrition/templates",{method:"POST",data:{meal_id:Number(id),name:r.content}})
        wx.showToast({title:ret.code===0?"已收藏":ret.message,icon:"none"})
      }catch(_){wx.showToast({title:"收藏失败",icon:"none"})}
    }})
  },
  toggleMealForm() {
    if (this.data.showMealForm) this.cancelMealEdit()
    else this.openMealForm()
  },
  newFood(food) {
    this.foodUid = (this.foodUid || 0) + 1
    return mealEditor.draft(this.foodUid, nutrients, food)
  },
  openMealForm(meal) {
    if (!this.data.currentRecordId || this.data.savingMeal) return
    this.clearFoodTasks()
    const type = meal ? meal.mealType || "extra" : "breakfast"
    const foods = meal ? [meal.firstFood, ...meal.otherFoods].map(food => this.newFood(food)) : [this.newFood()]
    const typeIndex = mealTypes.indexOf(type)
    const mealForm = {
      editingId: meal?.id || null, meal_type: type, typeIndex,
      meal_name: meal?.name || this.data.mealTypeNames[typeIndex], foods
    }
    this.setData({ showMealForm: true, mealForm }, () => {
      wx.pageScrollTo?.({ selector: "#meal-editor", duration: 200 })
    })
    foods.forEach((row, index) => {
      if (row.result?.uncertain || (!row.result && row.name && !row.manualOnly)) this.resolveFood(index)
    })
  },
  editMeal(event) {
    const meal = this.data.records.meals.find(item => item.id === Number(event.currentTarget.dataset.id))
    if (!meal || this.data.savingMeal) return
    if (this.data.showMealForm && this.data.mealForm.foods.some(row => row.name || row.amount || Object.values(row.manual).some(Boolean))) {
      wx.showModal({ title: "餐食尚未保存", content: "切换到另一餐将放弃正在编辑的内容。", confirmText: "放弃修改",
        success: ({ confirm }) => { if (confirm) this.openMealForm(meal) } })
      return
    }
    this.openMealForm(meal)
  },
  cancelMealEdit() {
    this.clearFoodTasks()
    if (this.data.showMealForm) this.setData({ showMealForm: false, mealForm: { foods: [] } })
  },
  chooseMealType(event) {
    if (this.data.savingMeal) return
    const i = Number(event.detail.value)
    this.setData({ "mealForm.typeIndex": i, "mealForm.meal_type": mealTypes[i],
      "mealForm.meal_name": this.data.mealTypeNames[i] })
  },
  addFood() {
    if (this.data.savingMeal || this.data.mealForm.foods.length >= 50) return
    const row = this.newFood()
    this.setData({ "mealForm.foods": [...this.data.mealForm.foods, row] }, () => {
      wx.pageScrollTo?.({ selector: `#food-${row.uid}`, duration: 200 })
    })
  },
  removeFood(event) {
    const foods = this.data.mealForm.foods
    if (this.data.savingMeal || foods.length <= 1) return
    const uid = Number(event.currentTarget.dataset.uid)
    this.stopFoodTask(uid)
    this.setData({ "mealForm.foods": foods.filter(row => row.uid !== uid) })
  },
  foodIndex(uid) {
    return this.data.mealForm.foods.findIndex(row => row.uid === Number(uid))
  },
  patchFood(index, changes) {
    const patch = {}
    for (const field of Object.keys(changes)) patch[`mealForm.foods[${index}].${field}`] = changes[field]
    this.setData(patch)
  },
  editMealField(event) {
    const { uid, field } = event.currentTarget.dataset
    const index = this.foodIndex(uid)
    if (index < 0 || this.data.savingMeal) return
    const row = this.data.mealForm.foods[index]
    const value = event.detail.value
    if (field === "name" || field === "amount") {
      if (row[field] === value) return
      const changes = { [field]: value }
      if (field === "name") changes.foodId = ""
      this.patchFood(index, changes)
      this.resolveFood(index)
    } else if (nutrients.some(n => n.key === field)) {
      this.patchFood(index, { [`manual.${field}`]: value })
      // An override loaded from history can hide a value we never received.
      if (!value && !row.manualOnly && !row.result?.auto[field]) this.resolveFood(index)
    }
  },
  toggleFoodManual(event) {
    const index = this.foodIndex(event.currentTarget.dataset.uid)
    if (index < 0 || this.data.savingMeal) return
    this.patchFood(index, { manualOnly: event.detail.value, foodId: "" })
    this.resolveFood(index)
  },
  selectFood(event) {
    const { uid, id } = event.currentTarget.dataset
    const index = this.foodIndex(uid)
    const row = this.data.mealForm.foods[index]
    if (this.data.savingMeal || !row?.result?.options.some(option => option.id === id)) return
    this.patchFood(index, { foodId: id })
    this.resolveFood(index, 0)
  },
  clearFoodSelection(event) {
    const index = this.foodIndex(event.currentTarget.dataset.uid)
    if (index < 0 || this.data.savingMeal) return
    this.patchFood(index, { foodId: "" })
    this.resolveFood(index, 0)
  },
  retryFood(event) {
    const index = this.foodIndex(event.currentTarget.dataset.uid)
    if (index >= 0 && !this.data.savingMeal) this.resolveFood(index, 0)
  },
  stopFoodTask(uid) {
    const task = this.foodTasks?.[uid]
    if (task) {
      clearTimeout(task.timer)
      delete this.foodTasks[uid]
    }
  },
  clearFoodTasks() {
    for (const uid of Object.keys(this.foodTasks || {})) this.stopFoodTask(uid)
  },
  resolveFood(index, delay = 320) {
    const row = this.data.mealForm.foods[index]
    const uid = row.uid
    this.stopFoodTask(uid)
    const pending = !!row.name.trim() && !row.manualOnly
    this.patchFood(index, { result: null, pending, error: "" })
    if (!pending) return
    if (!this.foodTasks) this.foodTasks = {}
    const task = this.foodTasks[uid] = {}
    // A sibling can disappear during a request. Track the row and its latest task separately.
    task.timer = setTimeout(async () => {
      if (this.foodTasks[uid] !== task) return
      let patch
      try {
        const data = mealEditor.payload(this.data.mealForm.foods[this.foodIndex(uid)], nutrients)
        const response = await api.request("/nutrition/resolve", { method: "POST", data })
        if (response?.code !== 0) throw new Error(response?.message || "估算失败")
        const { food, candidates } = response.data || {}
        const result = mealEditor.preview(food, candidates, nutrients, data.amount)
        patch = { result, pending: false }
        if (result.uncertain || food.estimate.status === "unknown") patch.foodId = ""
      } catch (error) {
        patch = { pending: false, error: error.message || "暂时无法估算" }
      }
      if (this.foodTasks[uid] !== task) return
      delete this.foodTasks[uid]
      const currentIndex = this.foodIndex(uid)
      if (currentIndex >= 0) this.patchFood(currentIndex, patch)
    }, delay)
  },
  async saveMeal() {
    const { savingMeal, currentRecordId, mealForm: form } = this.data
    if (savingMeal || !currentRecordId || !form.foods.length) return
    const foods = []
    for (const row of form.foods) {
      try {
        foods.push(mealEditor.payload(row, nutrients))
      } catch (error) {
        wx.pageScrollTo?.({ selector: `#food-${row.uid}`, duration: 200 })
        wx.showToast({ title: `食物 ${foods.length + 1}：${error.message}`, icon: "none" })
        return
      }
    }
    const payload = { meal_type: form.meal_type, meal_name: form.meal_name, foods }
    this.setData({ savingMeal: true })
    try {
      const response = form.editingId
        ? await api.updateMeal(form.editingId, payload)
        : await api.addMeal(currentRecordId, payload)
      if (response.code !== 0) throw new Error(response.message)
      if (this.disposed || currentRecordId !== this.data.currentRecordId) return
      this.cancelMealEdit()
      this.loadMeals(currentRecordId, true)
      wx.showToast({ title: form.editingId ? "饮食已更新" : "饮食已保存", icon: "success" })
    } catch (error) {
      if (!this.disposed) wx.showToast({ title: error.message || "保存失败", icon: "none" })
    } finally {
      if (!this.disposed) this.setData({ savingMeal: false })
    }
  },
  deleteMeal(event) {
    const mealId = Number(event.currentTarget.dataset.id)
    const recordId = this.data.currentRecordId
    if (!recordId || this.data.savingMeal || this.data.showMealForm) return
    wx.showModal({
      title: "删除饮食记录",
      content: "确定删除这一餐吗？",
      success: async ({ confirm }) => {
        if (!confirm || this.disposed || this.data.savingMeal || recordId !== this.data.currentRecordId) return
        this.setData({ savingMeal: true })
        try {
          const response = await api.deleteMeal(mealId)
          if (response.code !== 0) throw new Error(response.message)
          if (!this.disposed && recordId === this.data.currentRecordId) this.loadMeals(recordId, true)
        } catch (error) {
          if (!this.disposed) wx.showToast({ title: error.message || "删除失败", icon: "none" })
        } finally {
          if (!this.disposed) this.setData({ savingMeal: false })
        }
      }
    })
  },
  editTaskName(event) {
    const index = Number(event.currentTarget.dataset.index)
    this.setData({
      [`records.tasks[${index}].name`]: event.detail.value
    })
    this.setData({ taskDirty: true })
  },
  async toggleTaskDone(event) {
    if (this.data.taskDirty || this.data.savingTasks) return wx.showToast({ title: "请先保存待办", icon: "none" })
    const index = Number(event.currentTarget.dataset.index)
    const task = this.data.records.tasks[index]
    if (!task || this.data.selectedDate !== chinaDay()) return
    this.setData({ savingTasks: true })
    try {
      const response = await api.updateDailyTask(task.id, { is_done: !task.done })
      if (response.code !== 0) throw new Error(response.message)
      if (this.data.records.tasks[index]?.id !== task.id) return
      const tasks = this.data.records.tasks.map((t, i) => i === index ? { ...t, done: !t.done } : t)
      const count = tasks.filter(t => t.done).length
      this.setData({ "records.tasks": tasks, completionRate: Math.round(count * 100 / tasks.length),
        "records.summaryCards[0].desc": `已完成 ${count} / ${tasks.length} 项待办。` })
    } catch (error) { wx.showToast({ title: error.message || "打卡失败", icon: "none" }) }
    finally { this.setData({ savingTasks: false }) }
  },
  addTaskItem() {
    this.setData({ "records.tasks": [...this.data.records.tasks, { id: "new-" + Date.now(), name: "", done: false }], taskDirty: true })
  },
  deleteTaskItem(event) {
    if (this.data.records.tasks.length <= 1) return wx.showToast({ title: "至少保留一项", icon: "none" })
    this.setData({ "records.tasks": this.data.records.tasks.filter((_, i) => i !== Number(event.currentTarget.dataset.index)), taskDirty: true })
  },
  async saveTaskTemplate() {
    const effective = this.data.selectedDate
    if (effective !== chinaDay() || this.data.savingTasks || !this.data.taskDirty) return
    const items = this.data.records.tasks.map((t, i) => ({ task_name: t.name.trim(), sort_order: i + 1 }))
    if (items.some(i => !i.task_name)) return wx.showToast({ title: "请填写待办名称", icon: "none" })
    this.setData({ savingTasks: true })
    try {
      const response = await api.updateTaskTemplate({ effective_date: effective, items })
      if (response.code !== 0) throw new Error(response.message)
      if (effective !== this.data.selectedDate) return
      const fresh = await api.getDailyTasks(this.data.currentRecordId)
      if (fresh.code !== 0) throw new Error(fresh.message)
      if (effective !== this.data.selectedDate) return
      const tasks = fresh.data.map(t => ({ id: t.id, name: t.task_name, done: t.is_done }))
      const count = tasks.filter(t => t.done).length
      this.setData({ "records.tasks": tasks, taskDirty: false, completionRate: Math.round(100 * count / tasks.length),
        "records.summaryCards[0].desc": `已完成 ${count} / ${tasks.length} 项待办。` })
      wx.showToast({ title: "待办已从今天生效", icon: "success" })
    } catch (error) { wx.showToast({ title: error.message || "保存失败，请重试", icon: "none" }) }
    finally { this.setData({ savingTasks: false }) }
  },
  toggleUploadOptions() {
    this.setData({
      "records.uploadOptionsVisible": !this.data.records.uploadOptionsVisible
    })
  },
  handleReportImage(file, source, reportType = "图片") {
    if (this.ocrTimer) {
      clearInterval(this.ocrTimer)
      this.ocrTimer = null
    }

    if (this.data.uploadingReport || this.data.records.isRecognizing || this.data.reportEditMode) return
    this.reportSeq = (this.reportSeq || 0) + 1
    this.setData({ ...indicatorPatch([]), "records.extractionNotes": [], uploadingReport: true, reportEditMode: false })
    const filePath = file.tempFilePath || ""
    const pathParts = filePath.split("/")
    const fallbackName = reportType === "PDF" ? "体检报告.pdf" : source === "拍照" ? "拍照体检报告.jpg" : "体检报告图片.jpg"

    this.setData({
      "records.uploadOptionsVisible": false,
      "records.hasReportFile": true,
      "records.isRecognizing": false,
      "records.ocrProgress": 0,
      "records.ocrProgressStyle": "width: 0%;",
      "records.selectedReport": {
        name: pathParts[pathParts.length - 1] || fallbackName,
        type: reportType,
        size: formatFileSize(file.size),
        source,
        status: "上传中",
        confidence: "待计算",
        preview: "正在上传到 Flask 后端"
      }
    })

    const uploadSource = reportType === "PDF" ? "pdf" : source === "拍照" ? "camera" : "album"
    return api.uploadReport(filePath, uploadSource, this.data.examDate||this.data.selectedDate).then((response) => {
      if (response.code !== 0) {
        this.setData({
          "records.selectedReport.status": "上传失败",
          "records.selectedReport.preview": response.message || "请检查后端接口是否启动"
        })
        return
      }

      this.setData({
        "records.selectedReport.state": "uploaded",
        "records.selectedReport.reportId": response.data.report_id,
        "records.selectedReport.status": "待识别",
        "records.selectedReport.preview": "已上传到后端，点击开始识别后读取 OCR 进度"
      })
      this.loadReportHistory()
    }).catch(() => {
      this.setData({
        "records.selectedReport.status": "上传失败",
        "records.selectedReport.preview": "后端未连接，请检查网络和服务地址"
      })
    }).finally(() => this.setData({ uploadingReport: false }))
  },
  chooseAlbumReport() {
    wx.chooseMedia({
      count: 1,
      mediaType: ["image"],
      sourceType: ["album"],
      success: (res) => {
        const file = res.tempFiles[0]
        this.handleReportImage(file, "相册图片")
      },
      fail: () => {
        wx.showToast({
          title: "未选择图片",
          icon: "none"
        })
      }
    })
  },
  takePhotoReport() {
    wx.chooseMedia({
      count: 1,
      mediaType: ["image"],
      sourceType: ["camera"],
      success: (res) => {
        const file = res.tempFiles[0]
        this.handleReportImage(file, "拍照")
      },
      fail: () => {
        wx.showToast({
          title: "未拍照",
          icon: "none"
        })
      }
    })
  },
  choosePdfReport() {
    wx.chooseMessageFile({
      count: 1,
      type: "file",
      extension: ["pdf"],
      success: (res) => {
        const file = res.tempFiles[0]
        this.handleReportImage({ tempFilePath: file.path, size: file.size }, "聊天文件", "PDF")
      },
      fail: () => wx.showToast({ title: "未选择 PDF", icon: "none" })
    })
  },
  async startRecognition() {
    const id = this.data.records.selectedReport.reportId
    if (!id || this.data.records.isRecognizing || this.data.reportEditMode) return
    this.setData({ "records.isRecognizing": true, "records.ocrProgress": 0,
      "records.ocrProgressStyle": "width: 0%;", "records.selectedReport.status": "识别中",
      "records.selectedReport.preview": "正在读取报告，请稍候" })
    try {
      let resp = await api.startReportRecognize(id)
      const until=Date.now()+310000
      while(resp.code===0 && ["recognizing","extracting"].includes(resp.data.status)){
        if(this.disposed || id!==this.data.records.selectedReport.reportId)return
        this.setData(reportProgress(resp.data))
        if(Date.now()>until)throw Error("请稍后刷新报告")
        await new Promise(resolve=>setTimeout(resolve,900))
        resp=await api.getReportProgress(id)
      }
      if (resp.code !== 0) throw new Error(resp.message)
      if (this.disposed || id!==this.data.records.selectedReport.reportId) return
      this.setData(reportProgress(resp.data))
      const success = resp.data.status === "review_pending"
      wx.showToast({ title: success ? "请核对识别结果" : "未识别，可手动录入", icon: "none" })
      this.loadReportHistory()
    } catch (error) {
      wx.showToast({ title: error.message || "请求失败，请检查报告状态", icon: "none" })
    } finally {
      clearTimeout(this.ocrTimer)
      if (!this.disposed) {
        this.setData({ "records.isRecognizing": false })
        await this.loadReportDetail(id)
      }
    }
  },
  onUnload() {
    this.planSeq=(this.planSeq||0)+1
    this.compareSeq=(this.compareSeq||0)+1
    clearInterval(this.reminderTimer)
    this.disposed = true
    this.consentCheck = null
    this.unsubscribeConsent?.()
    this.mealSeq = (this.mealSeq || 0) + 1
    this.clearFoodTasks()
    clearTimeout(this.ocrTimer)
    clearTimeout(this.midnightTimer)
    this.disposeChart()
  }
})
