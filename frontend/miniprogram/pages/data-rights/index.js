const api = require("../../services/api")

const CATEGORY_LABELS = {
  account: "账号资料",
  health_profile: "健康档案",
  settings: "提醒设置",
  consent: "授权记录",
  daily_records: "每日记录",
  vital_records: "健康指标",
  meal_records: "饮食记录",
  task_templates: "待办模板",
  task_template_items: "模板项目",
  daily_tasks: "每日待办",
  health_alerts: "健康提醒",
  medical_reports: "体检报告",
  report_indicators: "报告指标",
  ai_conversations: "AI会话",
  ai_messages: "AI消息"
}

function displayTime(value) {
  if (!value) return ""
  const date = new Date(value)
  if (isNaN(date.getTime())) return value.replace("T", " ")
  const pad = n => String(n).padStart(2, "0")
  return date.getFullYear() + "-" + pad(date.getMonth() + 1) + "-" + pad(date.getDate()) +
    " " + pad(date.getHours()) + ":" + pad(date.getMinutes())
}

Page({
  data: {
    isExporting: false,
    isWithdrawing: false,
    status: "查询中", statusError: false,
    consentComplete: false,
    consentUpdatedAt: "",
    lastExportAt: "",
    categories: Object.keys(CATEGORY_LABELS).map((key) => ({ key, label: CATEGORY_LABELS[key], count: "-" }))
  },
  onLoad(options = {}) {
    this.fromConsent = options.from === "consent"
  },
  reauthorize() {
    if (this.fromConsent) wx.navigateBack()
    else wx.navigateTo({ url: "/pages/consent/index?review=1&from=rights" })
  },
  onShow() {
    if (this.data.isWithdrawing) return
    const token = this.request = {}
    this.setData({ status: "查询中", statusError: false, consentComplete: false })
    return api.getConsents().then((response) => {
      if (response.code !== 0) throw new Error(response.message)
      if (token !== this.request) return
      this.setData({
        status: response.data.required_complete ? "已授权" : response.data.withdrawn_at ? "已撤回" : "待确认",
        consentComplete: Boolean(response.data.required_complete),
        consentUpdatedAt: displayTime(response.data.withdrawn_at || response.data.accepted_at)
      })
    }).catch(() => {
      if (token === this.request) this.setData({ status: "查询失败", statusError: true, consentUpdatedAt: "" })
    })
  },
  withdrawConsent() {
    if (!this.data.consentComplete || this.data.isWithdrawing || this.data.isExporting) return
    wx.showModal({
      title: "撤回健康数据授权",
      content: "撤回后，每日记录、健康趋势、体检报告和AI健康上下文将立即停用；账号资料、协议查看与个人数据导出仍可使用。你可以稍后重新授权。",
      confirmText: "确认撤回",
      confirmColor: "#b91c1c",
      success: ({ confirm }) => { if (confirm) this.withdrawConsentConfirmed() }
    })
  },
  withdrawConsentConfirmed() {
    if (this.data.isWithdrawing || this.data.isExporting || !this.data.consentComplete) return Promise.resolve()
    this.request = null
    this.setData({ isWithdrawing: true })
    return api.withdrawHealthConsent().then((response) => {
      if (response.code !== 0) throw new Error(response.message)
      this.setData({ status: "已撤回", consentComplete: false, consentUpdatedAt: displayTime(response.data.withdrawn_at) })
      wx.showToast({ title: "授权已撤回", icon: "success" })
      wx.reLaunch({ url: "/pages/consent/index" })
    }).catch((error) => wx.showToast({ title: error.message || "撤回失败", icon: "none" }))
      .finally(() => this.setData({ isWithdrawing: false }))
  },
  async exportData() {
    if (this.data.isExporting || this.data.isWithdrawing) return
    if (!wx.canIUse("shareFileMessage")) {
      wx.showModal({ title: "暂不支持分享文件", content: "请更新微信后再导出数据副本。", showCancel: false })
      return
    }
    this.setData({ isExporting: true })
    const fs = wx.getFileSystemManager()
    const filePath = wx.env.USER_DATA_PATH + "/three-high-data-" + Date.now() + ".json"
    try {
      const response = await api.exportMyData()
      if (response.code !== 0) throw new Error()
      const payload = response.data
      const categories = Object.keys(CATEGORY_LABELS).map(key => ({
        key, label: CATEGORY_LABELS[key], count: payload.counts[key] || 0
      }))
      await new Promise((resolve, reject) => fs.writeFile({
        filePath, data: JSON.stringify(payload, null, 2), encoding: "utf8",
        success: resolve, fail: reject
      }))
      this.setData({ categories, lastExportAt: displayTime(payload.generated_at) })
      await new Promise((resolve, reject) => wx.shareFileMessage({
        filePath, fileName: "三高健康管理-个人数据副本.json", success: resolve, fail: reject
      }))
    } catch (error) {
      const cancelled = /cancel/i.test(error.errMsg || "")
      wx.showToast({ title: cancelled ? "已取消分享" : "导出失败，请稍后重试", icon: "none" })
    } finally {
      fs.unlink({ filePath, fail: () => {} })
      this.setData({ isExporting: false })
    }
  }
})
