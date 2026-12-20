const api = require("../../services/api")

function checked(values) {
  return ["agreement", "privacy", "health"].every(key => values.includes(key))
}

Page({
  data: {
    acceptedValues: [], isSaving: false, loading: true, versions: {}, loadError: "",
    review: false, complete: false, firstUse: false, nickname: "", avatar: ""
  },
  onLoad(options = {}) {
    this.setData({ review: options.review === "1", fromRights: options.from === "rights" })
    return this.loadConsent()
  },
  async loadConsent() {
    this.setData({ loading: true, loadError: "", acceptedValues: [] })
    try {
      const response = await api.getConsents()
      if (response.code !== 0) throw new Error()
      const status = response.data
      this.setData({ versions: status.versions || {}, complete: !!status.required_complete,
        firstUse: !status.required_complete && !status.accepted_at && !status.withdrawn_at })
      if (status.required_complete && !this.data.review) this.finish()
    } catch (_) {
      this.setData({ loadError: "无法读取授权状态，请检查网络后重试。" })
    } finally {
      this.setData({ loading: false })
    }
  },
  finish() {
    if (this.data.review && getCurrentPages().length > 1) wx.navigateBack()
    else wx.switchTab({ url: "/pages/daily/index" })
  },
  chooseAvatar(event) {
    if (!this.data.isSaving && event.detail.avatarUrl) this.setData({ avatar: event.detail.avatarUrl })
  },
  clearAvatar() {
    if (!this.data.isSaving) this.setData({ avatar: "" })
  },
  editNickname(event) {
    if (!this.data.isSaving) this.setData({ nickname: event.detail.value })
  },
  changeConsent(event) {
    if (!this.data.isSaving) this.setData({ acceptedValues: event.detail.value })
  },
  openDocument(event) {
    wx.navigateTo({ url: "/pages/legal/index?type=" + event.currentTarget.dataset.type })
  },
  openRights() {
    if (!this.data.isSaving) wx.navigateTo({ url: "/pages/data-rights/index?from=consent" })
  },
  async submitConsent() {
    const { acceptedValues, isSaving, loading, loadError, complete, firstUse, avatar } = this.data
    if (loading || loadError || isSaving || complete || !checked(acceptedValues)) return
    const nickname = this.data.nickname.trim()
    this.setData({ isSaving: true })
    try {
      const response = await api.acceptConsents({
        privacy_policy_accepted: true, user_agreement_accepted: true, health_data_consent: true
      })
      if (response.code !== 0 || !response.data.required_complete) throw new Error()
      this.setData({ complete: true })
    } catch (_) {
      this.setData({ isSaving: false })
      wx.showToast({ title: "授权保存失败，请重试", icon: "none" })
      return
    }
    const failed = []
    if (firstUse) {
      if (nickname) {
        try {
          if ((await api.updateMineProfile({ nickname })).code !== 0) failed.push("昵称")
        } catch (_) { failed.push("昵称") }
      }
      if (avatar) {
        try {
          if ((await api.uploadMineAvatar(avatar)).code !== 0) failed.push("头像")
        } catch (_) { failed.push("头像") }
      }
    }
    this.setData({ isSaving: false })
    if (failed.length) {
      wx.showModal({ title: "授权已保存", content: failed.join("、") + "未保存，可稍后在「我的」中补充。",
        showCancel: false, complete: () => this.finish() })
    } else {
      this.finish()
    }
  }
})
