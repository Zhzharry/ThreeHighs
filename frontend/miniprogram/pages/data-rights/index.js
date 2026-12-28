const api = require("../../services/api")

const CATEGORY_LABELS = {
  account: "账号资料",
  health_profile: "健康档案",
  settings: "提醒设置",
  consent: "授权记录",
  daily_records: "每日记录",
  body_measurements: "身体测量",
  energy_logs: "能量记录",
  weight_goals: "体重目标",
  workouts: "训练记录",
  workout_plans: "训练计划",
  health_readings: "三高测量",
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

function categoriesFor(payload) {
  const keys = Object.keys(payload ? payload.data : CATEGORY_LABELS)
  return keys.map(key => ({
    key,
    label: Object.prototype.hasOwnProperty.call(CATEGORY_LABELS, key) ? CATEGORY_LABELS[key] : key,
    count: payload && Number.isInteger(payload.counts[key]) ? payload.counts[key] : "-"
  }))
}

async function clearFitnessStorage() {
  const fitness = getCurrentPages().find(page => page.route === "pages/fitness/index")
  if (fitness) {
    // The live editor must cancel pending saves before removing its storage.
    if (await fitness.clearLocalFitness() === false) throw new Error()
    return
  }
  const response = await api.getMineProfile()
  const id = response.code === 0 && response.data && response.data.user && response.data.user.id
  if (!/^[1-9]\d*$/.test(String(id))) throw new Error()
  const key = "fitness:v1:" + (api.getRuntimeConfig ? api.getRuntimeConfig().apiBaseUrl + ":" : "") + id
  wx.removeStorageSync(key)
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
    previewReady: false,
    isClearing: false,
    isWithdrawing: false,
    status: "查询中", statusError: false,
    consentComplete: false,
    consentUpdatedAt: "",
    lastExportAt: "",
    categories: categoriesFor()
  },
  onLoad(options = {}) {
    this.fromConsent = options.from === "consent"
  },
  onHide() {
    this.cancelExport()
  },
  onUnload() {
    this.request = this.exportRequest = this.exportJSON = null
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
  closeAccount(){
    wx.showModal({title:"永久删除个人和健康数据",editable:true,placeholderText:"输入“永久注销”确认，无法恢复",success:async r=>{
      if(!r.confirm || r.content!=="永久注销") return
      try {
        const me=await api.getMineProfile()
        const id=me.data.user.id
        const token=wx.getStorageSync("access_token")
        const ret=await api.request("/me/account",{method:"DELETE",data:{confirmation:r.content}})
        if(ret.code!==0)throw Error(ret.message)
        if(token!==wx.getStorageSync("access_token"))return
        wx.removeStorageSync("fitness:v1:"+api.getRuntimeConfig().apiBaseUrl+":"+id)
        wx.removeStorageSync("access_token")
        api.requireConsent(false)
        this.setData({status:"已注销",consentComplete:false})
        wx.showModal({title:"账号已注销",content:ret.data.pending_files?"部分文件待清理，请联系管理员":"个人数据已删除，请关闭小程序。",showCancel:false,success:()=>wx.exitMiniProgram()})
      }catch(e){wx.showToast({title:e.message||"注销未完成",icon:"none"})}
    }})
  },
  withdrawConsent() {
    if (!this.data.consentComplete || this.data.isWithdrawing || this.data.isExporting || this.data.isClearing) return
    wx.showModal({
      title: "撤回健康数据授权",
      content: "撤回后将暂停每日记录、运动与体测、三高监测、趋势、报告及 AI 健康上下文。已有记录和本机草稿、收藏会保留。仍可导出副本或单独清除本机运动数据。",
      confirmText: "确认撤回",
      confirmColor: "#b91c1c",
      success: ({ confirm }) => { if (confirm) this.withdrawConsentConfirmed() }
    })
  },
  withdrawConsentConfirmed() {
    if (this.data.isWithdrawing || this.data.isExporting || this.data.isClearing || !this.data.consentComplete) return Promise.resolve()
    this.cancelExport()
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
  async clearLocalFitness() {
    if (this.data.isClearing || this.data.isWithdrawing || this.data.isExporting) return
    this.setData({ isClearing: true })
    try {
      const confirmed = await new Promise((resolve, reject) => wx.showModal({
        title: "清除本机运动数据？",
        content: "当前账号在本机的训练草稿和动作收藏将被清除，无法恢复。已保存到服务器的记录不受影响。",
        confirmText: "确认清除", confirmColor: "#b91c1c",
        success: result => resolve(result.confirm), fail: reject
      }))
      if (!confirmed) return
      await clearFitnessStorage()
      wx.showToast({ title: "本机运动数据已清除", icon: "success" })
    } catch (_) {
      wx.showToast({ title: "清除失败，请重试", icon: "none" })
    } finally {
      this.setData({ isClearing: false })
    }
  },
  cancelExport() {
    this.exportRequest = this.exportJSON = null
    if (this.data.previewReady) {
      this.setData({ previewReady: false, lastExportAt: "", categories: categoriesFor() })
    }
  },
  async exportData() {
    if (this.data.isExporting || this.data.isWithdrawing || this.data.isClearing || this.data.previewReady) return
    if (!wx.canIUse("shareFileMessage")) {
      wx.showModal({ title: "暂不支持分享文件", content: "请更新微信后再导出数据副本。", showCancel: false })
      return
    }
    this.setData({ isExporting: true })
    const token = this.exportRequest = {}
    try {
      const response = await api.exportMyData()
      if (token !== this.exportRequest) return
      const payload = response.data
      if (response.code !== 0 || !payload || !payload.data || !payload.counts) throw new Error()
      const categories = categoriesFor(payload)
      // Only the summary crosses the view bridge. Share this exact snapshot once.
      this.exportJSON = JSON.stringify(payload, null, 2)
      this.setData({ categories, lastExportAt: displayTime(payload.generated_at), previewReady: true })
      wx.pageScrollTo({ scrollTop: 0, duration: 0 })
    } catch (_) {
      if (token === this.exportRequest) wx.showToast({ title: "生成失败，请重试", icon: "none" })
    } finally {
      this.setData({ isExporting: false })
    }
  },
  async shareData() {
    if (!this.data.previewReady || !this.exportJSON || this.data.isExporting || this.data.isWithdrawing || this.data.isClearing) return
    const token = this.exportRequest
    const fs = wx.getFileSystemManager()
    const filePath = wx.env.USER_DATA_PATH + "/three-high-data-" + Date.now() + ".json"
    this.setData({ isExporting: true })
    try {
      await new Promise((resolve, reject) => fs.writeFile({
        filePath, data: this.exportJSON, encoding: "utf8",
        success: resolve, fail: reject
      }))
      if (token !== this.exportRequest) return
      await new Promise((resolve, reject) => wx.shareFileMessage({
        filePath, fileName: "三高健康管理-个人数据副本.json", success: resolve, fail: reject
      }))
    } catch (error) {
      const cancelled = /cancel/i.test(error.errMsg || "")
      wx.showToast({ title: cancelled ? "已取消分享" : "导出失败，请稍后重试", icon: "none" })
    } finally {
      fs.unlink({ filePath, fail: () => {} })
      this.cancelExport()
      this.setData({ isExporting: false })
    }
  }
})
