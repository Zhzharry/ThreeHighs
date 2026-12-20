const fullWeekText = ["星期日", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六"]
const monthWeekdays = ["一", "二", "三", "四", "五", "六", "日"]
const api = require("../../services/api")
const echarts = require("../../ec-canvas/echarts")

let trendChart = null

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

// The daily summary treats omissions as zero. Only food details distinguish the two.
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
  const amount = sum > 0 && sum < 0.01 ? "<0.01" : Number(sum.toFixed(2))
  return { sum, complete, value: `${complete ? "" : "已知小计 "}${amount} ${unit}` }
}

function mapNutrition(meals = []) {
  const foods = []
  for (const meal of meals) {
    if (meal.foods?.length) foods.push(...meal.foods)
    else foods.push(null)
  }
  return [
    ["calories", "热量", 0.05, Infinity],
    ["sugar", "糖分", 2, 50],
    ["fat", "脂肪", 1.6, 60],
    ["salt", "盐分", 18, 5]
  ].map(([key, label, scale, limit]) => {
    const { sum, complete, value } = nutrient(foods, key)
    const progress = complete ? Math.min(Math.round(sum * scale), 100) : null
    return { label, value, complete, progress, warn: complete && sum > limit,
      progressStyle: complete ? `width: ${progress}%;` : "" }
  })
}

function mapMeals(meals = []) {
  return meals.map((meal) => {
    const foods = meal.foods || []
    const calories = nutrient(foods, "calories").value

    return {
      id: meal.id,
      mealType: meal.meal_type,
      firstFood: foods[0] || {}, otherFoods: foods.slice(1),
      name: meal.meal_name,
      text: foods.map((food) => `${food.name}${food.amount ? ` ${food.amount}` : ""}`).join("、") || "暂无食物明细",
      calories: calories === "待补" ? "热量待补" : calories,
      sugar: nutrient(foods, "sugar").value,
      salt: nutrient(foods, "salt").value,
      tag: "已记录"
    }
  })
}

function mapPredictions(predictions = []) {
  return predictions.map(item => ({
    date: shortDate(item.date),
    bp: (item.systolic_pressure || "—") + "/" + (item.diastolic_pressure || "—"),
    glucose: item.fasting_glucose || "—",
    post: item.postprandial_glucose || "—"
  }))
}

function mapIndicators(indicators = []) {
  return indicators.map((item) => ({
    id: item.id,
    name: item.indicator_name,
    indicatorCode: item.indicator_code || "",
    value: String(item.value),
    unit: item.unit || "",
    range: item.reference_range || "",
    status: item.status || item.result_status || "unknown",
    riskLevel: item.risk_level || "low",
    result: ({normal:"正常", high:"偏高", low:"偏低", abnormal:"异常"})[item.status || item.result_status] || "待核对"
  }))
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

Page({
  data: {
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
    reportStatusOptions: ["正常", "偏高", "偏低", "异常"],
    reportStatusValues: ["normal", "high", "low", "abnormal"],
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
    showMealForm: false,
    mealTypeNames: ["早餐", "午餐", "晚餐", "加餐"],
    vitalForm: {
      systolic_pressure: "",
      diastolic_pressure: "",
      fasting_glucose: "",
      postprandial_glucose: "",
      weight_kg: ""
    },
    mealForm: {
      editingId: null,
      meal_type: "breakfast",
      meal_name: "早餐",
      food_name: "",
      amount: "",
      calories: "",
      sugar: "",
      fat: "",
      salt: ""
    },
    monthWeekdays, monthCalendar: [], monthSummary: [],
    predictionNote: "正在读取预测数据",
    panels: [
      { key: "overview", name: "概览" },
      { key: "diet", name: "饮食" },
      { key: "trend", name: "趋势" },
      { key: "report", name: "报告" }
    ],
    records: {
      vitals: [], meals: [], tasks: [], reports: [], summaryCards: [], nutrition: [],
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
      uploadHistory: [], predictionList: [], alerts: []
    }
  },
  openMonitoring() {
    const date = this.data.selectedDate
    wx.navigateTo({url: "/pages/monitoring/index?date=" + (date > chinaDay() ? chinaDay() : date)})
  },
  onLoad() {
    this.refreshDay()
    this.loadReportHistory()
  },
  onShow() {
    clearTimeout(this.midnightTimer)
    const resume = this.refreshCalendarOnShow && this.data.todayText === chinaDay()
    this.refreshCalendarOnShow = false
    this.checkDay()
    // Other pages can change calendar marks. Reloading the diary would discard edits.
    if (resume) return this.loadCalendarMarks(this.data.showCalendarModal && this.calendarMonth || this.data.selectedDate)
  },
  checkDay() {
    if (this.data.todayText !== chinaDay()) {
      if (this.data.savingTasks || this.data.isCreatingRecord || this.data.isSavingVitals || this.data.savingMeal) {
        this.midnightTimer = setTimeout(() => this.checkDay(), 500)
        return
      }
      if (this.noteDirty || this.data.isSavingNote) {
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
    this.refreshCalendarOnShow = true
    clearTimeout(this.midnightTimer)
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
    if (this.data.activePanel !== "trend" || trendChart) return
    const component = this.selectComponent("#vitals-trend-chart")
    if (!component) return
    component.init((canvas, width, height, dpr) => {
      trendChart = echarts.init(canvas, null, { width, height, devicePixelRatio: dpr })
      canvas.setChart(trendChart)
      this.setData({ chartReady: true })
      this.renderTrendChart()
      return trendChart
    })
  },
  renderTrendChart() {
    if (!trendChart) return
    if (!this.data.trendPoints.length) {
      trendChart.clear()
      return
    }
    trendChart.setOption(trendOption(this.data.trendPoints), true)
  },
  loadDailyRecord(date) {
    const sequence = this.recordSequence = (this.recordSequence || 0) + 1
    this.setData({ loadingRecord: true, recordError: "" })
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
    if (record.id !== this.data.currentRecordId) this.noteDirty = false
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
      "records.nutrition": mapNutrition(),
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
      "records.nutrition": mapNutrition(),
      "records.tasks": [],
      "records.alerts": [{ id: "no-record", title: "暂无记录", content: "这一天还没有记录，历史日期不会自动套用最新待办模板。", riskLevel: "low", isRead: true }]
    })
  },
  loadMeals(recordId) {
    const seq = this.mealSeq = (this.mealSeq || 0) + 1
    this.setData({ "records.nutrition": [], "records.meals": [], mealStatus: "正在读取饮食记录…" })
    return api.getMeals(recordId).then((response) => {
      if (seq !== this.mealSeq || recordId !== this.data.currentRecordId) return
      if (response.code !== 0 || !Array.isArray(response.data?.meals)) throw new Error("饮食读取失败")

      this.setData({
        mealStatus: "",
        "records.meals": mapMeals(response.data.meals),
        "records.nutrition": mapNutrition(response.data.meals)
      })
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
    this.setData({ trendRange: range, trendLoading: true, trendError: "", trendPoints: [], "records.trendBars": [] })
    api.getVitalsTrend(range).then((response) => {
      if (requestSequence !== this.trendRequestSequence) return
      if (response.code !== 0) throw new Error(response.message || "趋势数据加载失败")

      const points = Array.isArray(response.data && response.data.points) ? response.data.points : []

      this.setData({
        trendRange: range,
        trendPoints: points.some(p => p.systolic_pressure || p.diastolic_pressure || p.fasting_glucose || p.postprandial_glucose) ? points : [],
        "records.trendBars": points.map((item) => ({
          day: item.date === todayText ? "今日" : shortDate(item.date),
          bp: Math.max(0, Math.round(Number(item.systolic_pressure || 0) * 0.8)),
          sugar: Math.max(0, Math.round(Number(item.fasting_glucose || 0) * 16))
        }))
      }, () => this.renderTrendChart())
    }).catch((error) => {
      if (requestSequence !== this.trendRequestSequence) return
      this.setData({ trendPoints: [], trendError: error.message || "趋势数据加载失败" }, () => this.renderTrendChart())
    }).finally(() => {
      if (requestSequence === this.trendRequestSequence) this.setData({ trendLoading: false })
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
  loadPredictionData() {
    const seq = this.forecastSeq = (this.forecastSeq || 0) + 1
    return api.getVitalsPrediction(3).then(response => {
      if (seq !== this.forecastSeq) return
      if (response.code !== 0) throw new Error(response.message)
      this.setData({ predictionNote: response.data.explanation, "records.predictionList": mapPredictions(response.data.predictions) })
    }).catch(() => {
      if (seq === this.forecastSeq) this.setData({ predictionNote: "无法获取估计，请稍后重试", "records.predictionList": [] })
    })
  },
  loadReportHistory() {
    api.getReportHistory().then((response) => {
      if (response.code !== 0) return

      this.setData({
        "records.uploadHistory": response.data.items.map((item) => ({
          id: item.id,
          name: item.file_name,
          type: item.file_name.endsWith(".pdf") ? "PDF" : "图片",
          time: item.report_date,
          status: reportLabels[item.status] || item.status
        }))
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
        "records.reports": mapIndicators(indicatorResponse.data)
      })
    }).catch((error) => wx.showToast({ title: error.message, icon: "none" }))
  },
  toggleReportEdit() {
    if (this.data.reportEditMode) {
      this.setData({ reportEditMode: false, "records.reports": this.originalIndicators })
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
    this.setData({ [`records.reports[${index}].${field}`]: event.detail.value })
  },
  changeReportStatus(event) {
    const index = Number(event.currentTarget.dataset.index)
    const optionIndex = Number(event.detail.value)
    const status = this.data.reportStatusValues[optionIndex]
    const labels = { normal: "正常", high: "偏高", low: "偏低", abnormal: "异常" }
    this.setData({ [`records.reports[${index}].status`]: status, [`records.reports[${index}].result`]: labels[status] })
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
    if (!items.length || items.some(i => !i.status || i.status === "unknown")) return wx.showToast({ title: "请补全指标和状态", icon: "none" })
    this.setData({ isSavingReport: true })
    api.updateReportIndicators(reportId, items).then((response) => {
      if (response.code !== 0) throw new Error(response.message)
      this.setData({ reportEditMode: false, "records.reports": mapIndicators(response.data), "records.selectedReport.state": "review_pending" })
      this.loadReportDetail(reportId)
      this.loadReportHistory()
      wx.showToast({ title: "指标纠正已保存", icon: "success" })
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
    api.confirmReport(reportId, "用户已核对报告指标").then((response) => {
      if (response.code !== 0) throw new Error(response.message)
      this.setData({ currentReportDetail: response.data, "records.selectedReport.status": "已确认", "records.selectedReport.state": "completed", "records.selectedReport.preview": response.data.summary })
      this.loadReportHistory()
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
          "records.selectedReport": { name: "暂未选择报告图片", type: "图片", size: "-", source: "待选择", status: "未上传", confidence: "待计算", preview: "点击上传框选择报告图片或直接拍照" }
        })
        this.loadReportHistory()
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
    const meta = getCalendarMeta(date)
    this.setData({ selectedDate: date, showCalendarModal: false, calendarTitle: meta.title,
      calendarLunar: meta.lunar, showMealForm: false, completionRate: 0, currentRecordId: null,
      vitalForm: emptyVitals(), "records.meals": [], "records.nutrition": [], monthSummary: [] })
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

    if (trendChart) {
      trendChart.dispose()
      trendChart = null
    }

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
  toggleMealForm() {
    const nextVisible = !this.data.showMealForm
    this.setData({
      showMealForm: nextVisible,
      mealForm: nextVisible ? { editingId: null, meal_type: "breakfast", meal_name: "早餐", food_name: "", amount: "", calories: "", sugar: "", fat: "", salt: "" } : this.data.mealForm
    })
  },
  editMealField(event) {
    const field = event.currentTarget.dataset.field
    this.setData({ [`mealForm.${field}`]: event.detail.value })
  },
  chooseMealType(event) {
    const types = ["breakfast", "lunch", "dinner", "extra"]
    const names = ["早餐", "午餐", "晚餐", "加餐"]
    const index = Number(event.detail.value)
    this.setData({ "mealForm.meal_type": types[index], "mealForm.meal_name": names[index] })
  },
  saveMeal() {
    if (this.data.savingMeal) return
    const form = this.data.mealForm
    if (!this.data.currentRecordId || !form.food_name.trim()) {
      wx.showToast({ title: "请输入食物名称", icon: "none" })
      return
    }
    const payload = {
      meal_type: form.meal_type,
      meal_name: form.meal_name,
      foods: [{
        name: form.food_name.trim(),
        amount: form.amount.trim(),
        ...["calories","fat","sugar","salt","protein_g","carbs_g","fiber_g"].reduce((values,key) => {
          if (form[key] != null && String(form[key]).trim() !== "") values[key] = Number(form[key])
          return values
        },{})
      }, ...(form.otherFoods || [])]
    }
    this.setData({ savingMeal: true })
    const requestTask = form.editingId
      ? api.updateMeal(form.editingId, payload)
      : api.addMeal(this.data.currentRecordId, payload)
    requestTask.then((response) => {
      if (response.code !== 0) throw new Error(response.message)
      this.setData({
        showMealForm: false,
        mealForm: { editingId: null, meal_type: "breakfast", meal_name: "早餐", food_name: "", amount: "", calories: "", sugar: "", fat: "", salt: "" }
      })
      this.loadMeals(this.data.currentRecordId)
      wx.showToast({ title: form.editingId ? "饮食已更新" : "饮食已保存", icon: "success" })
    }).catch((error) => wx.showToast({ title: error.message || "保存失败", icon: "none" }))
      .finally(() => this.setData({ savingMeal: false }))
  },
  editMeal(event) {
    const mealId = Number(event.currentTarget.dataset.id)
    const meal = this.data.records.meals.find((item) => item.id === mealId)
    if (!meal) return
    const food = meal.firstFood || {}
    this.setData({
      showMealForm: true,
      mealForm: {
        editingId: meal.id, otherFoods: meal.otherFoods,
        meal_type: meal.mealType || "extra",
        meal_name: meal.name,
        food_name: food.name || "",
        amount: food.amount || "",
        ...["calories","fat","sugar","salt","protein_g","carbs_g","fiber_g"].reduce((values,key) => {
          values[key] = food[key] == null ? "" : String(food[key])
          return values
        },{})
      }
    })
  },
  cancelMealEdit() {
    this.setData({ showMealForm: false, "mealForm.editingId": null })
  },
  deleteMeal(event) {
    const mealId = Number(event.currentTarget.dataset.id)
    wx.showModal({
      title: "删除饮食记录",
      content: "确定删除这一餐吗？",
      success: ({ confirm }) => {
        if (!confirm) return
        api.deleteMeal(mealId).then((response) => {
          if (response.code === 0) this.loadMeals(this.data.currentRecordId)
        })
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
    this.setData({ "records.reports": [], uploadingReport: true, reportEditMode: false })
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
    api.uploadReport(filePath, uploadSource, this.data.selectedDate).then((response) => {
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
    const poll = async () => {
      try {
        const resp = await api.getReportProgress(id)
        if (!this.data.records.isRecognizing || this.data.records.selectedReport.reportId !== id || this.disposed) return
        if (resp.code === 0) {
          const progress = resp.data.progress
          this.setData({ "records.ocrProgress": progress, "records.ocrProgressStyle": "width: " + progress + "%;" })
        }
      } catch (_) { /* Final status is returned by the recognition request. */ }
      if (!this.disposed && this.data.records.isRecognizing) this.ocrTimer = setTimeout(poll, 900)
    }
    this.ocrTimer = setTimeout(poll, 450)
    try {
      const resp = await api.startReportRecognize(id)
      if (resp.code !== 0) throw new Error(resp.message)
      if (this.disposed) return
      const success = resp.data.status === "review_pending"
      wx.showToast({ title: success ? "请核对识别结果" : "未识别，可手动录入", icon: "none" })
      this.loadReportHistory()
    } catch (error) {
      wx.showToast({ title: error.message || "请求失败，请检查报告状态", icon: "none" })
    } finally {
      clearTimeout(this.ocrTimer)
      if (!this.disposed) {
        this.setData({ "records.isRecognizing": false })
        this.loadReportDetail(id)
      }
    }
  },
  onUnload() {
    this.disposed = true
    clearTimeout(this.ocrTimer)
    clearTimeout(this.midnightTimer)
    if (trendChart) {
      trendChart.dispose()
      trendChart = null
    }
  }
})
