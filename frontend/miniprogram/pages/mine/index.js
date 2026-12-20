const api = require("../../services/api")

const chronicLabels = { hypertension: "高血压", diabetes: "高血糖", hyperlipidemia: "高血脂" }
const fields = [
  { key: "gender", label: "性别", options: ["未填写", "男", "女", "其他"] },
  { key: "age", label: "年龄（岁）", type: "number", min: 1, max: 120 },
  { key: "height_cm", label: "身高（厘米）", type: "digit", min: 80, max: 240 },
  { key: "weight_kg", label: "体重（公斤）", type: "digit", min: 20, max: 300 },
  { key: "bmi", label: "身体质量指数（BMI）", readonly: true },
  { key: "chronic_types", label: "三高类型（可多选）" },
  { key: "medical_history", label: "既往病史" },
  { key: "medications", label: "当前用药" }
]

function maskPhone(phone) {
  const value = String(phone || "").trim()
  if (!value) return ""
  return /^\d{3}[\d*]{4}\d{4}$/.test(value) ? value.slice(0, 3) + "****" + value.slice(-4) : "已填写"
}

function healthForm(profile) {
  const types = profile.chronic_types || []
  return fields.map(field => {
    if (field.key === "chronic_types") {
      const choices = Object.keys(chronicLabels).map(code => ({
        code, label: chronicLabels[code],
        checked: types.length ? types.includes(code) : (profile.disease_type || "").includes(chronicLabels[code])
      }))
      return { ...field, choices, value: choices.filter(c => c.checked).map(c => c.code) }
    }
    const value = field.key === "medications" && profile.medications == null
      ? profile.medication : profile[field.key]
    if (field.options) return { ...field, value: value || "", selected: Math.max(0, field.options.indexOf(value)) }
    return { ...field, value: value == null ? "" : String(value) }
  })
}

function normalized(item) {
  const value = item.value
  if (item.choices) return value.join(",")
  if (item.type && value && /^\d+(\.\d{1,2})?$/.test(value)) return String(Number(value))
  return value.trim()
}

function result(response) {
  if (!response || response.code !== 0 || !response.data) throw new Error(response && response.message)
  return response.data
}

function tip(title) {
  wx.showToast({ title, icon: "none" })
}

Page({
  data: {
    loading: true, loadError: false,
    user: { name: "", avatar: "我", phone: "", avatarUrl: "", age: "" },
    profileForm: { nickname: "", phone: "", avatarUrl: "" },
    isProfileDirty: false, isSavingProfile: false,
    profileItems: [], isHealthProfileDirty: false, isSavingHealthProfile: false,
    settingValues: null, isSavingSettings: false, settingsError: false,
    consentStatus: {}, consentLabel: "查询中"
  },
  onShow() {
    this.loadMineData()
    this.loadConsent()
    this.loadSettings()
  },
  async loadMineData() {
    if (this.fetching || this.data.isSavingProfile || this.data.isSavingHealthProfile) return
    const revision = this.revision
    this.fetching = true
    this.setData({ loading: !this.saved, loadError: false })
    try {
      const { user, health_profile: health } = result(await api.getMineProfile())
      if (revision !== this.revision) return
      const changedAccount = this.saved && this.saved.id !== user.id
      if (changedAccount || !this.data.isProfileDirty && !this.data.isSavingProfile) {
        this.setAccount(user)
      }
      if (changedAccount || !this.data.isHealthProfileDirty && !this.data.isSavingHealthProfile) {
        const profile = health || {}
        this.setHealth({ ...profile, age: profile.age == null ? user.age : profile.age })
      }
    } catch (_) {
      this.setData({ loadError: true })
    } finally {
      this.fetching = false
      this.setData({ loading: false })
    }
  },
  setAccount(user) {
    const nickname = user.nickname || ""
    const avatarUrl = user.avatar_url || ""
    // 已存号码仅显示掩码，输入框只承载用户主动填写的新号码。
    this.saved = { id: user.id, nickname, avatarUrl, phone: maskPhone(user.phone_masked || user.phone) }
    this.setData({
      user: { ...this.data.user, name: nickname || "未设置昵称", avatar: Array.from(nickname)[0] || "我",
        avatarUrl, phone: this.saved.phone },
      profileForm: { nickname, avatarUrl, phone: "" }, isProfileDirty: false
    })
  },
  setHealth(profile) {
    const profileItems = healthForm(profile)
    this.savedHealth = profileItems.map(normalized)
    this.setData({ profileItems, isHealthProfileDirty: false, "user.age": profile.age || "" })
  },
  async loadConsent() {
    const token = this.consentRequest = {}
    try {
      const status = result(await api.getConsents())
      if (token !== this.consentRequest) return
      this.setData({ consentStatus: status,
        consentLabel: status.required_complete ? "已授权" : status.withdrawn_at ? "已撤回" : "待确认" })
    } catch (_) {
      if (token === this.consentRequest) this.setData({ consentStatus: {}, consentLabel: "查询失败" })
    }
  },
  async loadSettings() {
    if (this.data.isSavingSettings) return
    const token = this.settingsRequest = {}
    this.setData({ settingsError: false })
    try {
      const values = result(await api.getSettings())
      if (token === this.settingsRequest) this.setData({ settingValues: values })
    } catch (_) {
      if (token === this.settingsRequest) this.setData({ settingsError: true })
    }
  },
  async saveSettings(event) {
    const previous = this.data.settingValues
    if (!previous || this.data.isSavingSettings) return
    this.settingsRequest = null
    const key = event.currentTarget.dataset.field
    const next = { ...previous, [key]: event.detail.value }
    this.setData({ isSavingSettings: true, settingValues: next })
    try {
      this.setData({ settingValues: result(await api.updateSettings(next)) })
      tip("提醒设置已保存")
    } catch (_) {
      this.setData({ settingValues: previous })
      tip("保存失败，已恢复原设置")
    } finally {
      this.setData({ isSavingSettings: false })
    }
  },
  applyProfileForm(changes) {
    if (!this.saved || this.data.isSavingProfile) return
    const form = { ...this.data.profileForm, ...changes }
    const dirty = form.nickname.trim() !== this.saved.nickname.trim() ||
      !!form.phone.trim() || form.avatarUrl !== this.saved.avatarUrl
    this.setData({ profileForm: form, isProfileDirty: dirty })
  },
  editUserField(event) {
    this.applyProfileForm({ [event.currentTarget.dataset.field]: event.detail.value })
  },
  chooseAvatar(event) {
    if (event.detail.avatarUrl) this.applyProfileForm({ avatarUrl: event.detail.avatarUrl })
  },
  resetAvatar() {
    this.applyProfileForm({ avatarUrl: this.saved.avatarUrl })
  },
  removeAvatar() {
    this.applyProfileForm({ avatarUrl: "" })
  },
  async saveUserProfile() {
    if (this.data.isSavingProfile || !this.data.isProfileDirty) return
    const form = this.data.profileForm
    const nickname = form.nickname.trim()
    const phone = form.phone.trim()
    const payload = {}
    if (nickname !== this.saved.nickname.trim()) {
      if (!nickname || Array.from(nickname).length > 30) return tip("昵称请填写 1 至 30 个字符")
      payload.nickname = nickname
    }
    if (phone) {
      if (!/^1[3-9]\d{9}$/.test(phone)) return tip("请填写正确的 11 位手机号")
      payload.phone = phone
    }
    this.revision = {}
    this.setData({ isSavingProfile: true })
    let partial = false
    try {
      if (Object.keys(payload).length) {
        const user = result(await api.updateMineProfile(payload))
        const pendingAvatar = form.avatarUrl !== this.saved.avatarUrl
        this.setAccount({ id: this.saved.id, avatar_url: this.saved.avatarUrl,
          nickname, phone: phone || this.saved.phone, ...user })
        if (pendingAvatar) this.setData({ "profileForm.avatarUrl": form.avatarUrl, isProfileDirty: true })
        partial = true
      }
      // 头像接口独立落库。重试只发送尚未成功的修改。
      if (this.data.isProfileDirty && form.avatarUrl !== this.saved.avatarUrl) {
        const avatar = result(await (form.avatarUrl ? api.uploadMineAvatar(form.avatarUrl) : api.deleteMineAvatar()))
        if (form.avatarUrl && !avatar.avatar_url) throw new Error()
        this.setAccount({ id: this.saved.id, nickname: this.saved.nickname, phone: this.saved.phone,
          avatar_url: avatar.avatar_url || "" })
      }
      tip("个人资料已保存")
    } catch (error) {
      tip(partial ? "其他资料已保存，头像请重试" : error.message || "保存失败，请重试")
    } finally {
      this.setData({ isSavingProfile: false })
    }
  },
  editProfileItem(event) {
    if (this.data.isSavingHealthProfile) return
    const index = Number(event.currentTarget.dataset.index)
    const items = this.data.profileItems.slice()
    const item = items[index]
    if (!item || item.readonly) return
    let value = event.detail.value
    if (item.options) value = Number(value) ? item.options[value] : ""
    if (item.choices) {
      const choices = item.choices.map(c => ({ ...c, checked: value.includes(c.code) }))
      items[index] = { ...item, choices, value: choices.filter(c => c.checked).map(c => c.code) }
    } else {
      items[index] = item.options ? { ...item, value, selected: Number(event.detail.value) } : { ...item, value }
    }
    this.setData({ profileItems: items,
      isHealthProfileDirty: items.some((entry, i) => normalized(entry) !== this.savedHealth[i]) })
  },
  async saveHealthProfile() {
    if (this.data.isSavingHealthProfile || !this.data.isHealthProfileDirty) return
    const payload = {}
    for (const [i, item] of this.data.profileItems.entries()) {
      if (item.readonly || normalized(item) === this.savedHealth[i]) continue
      if (item.type) {
        const pattern = item.type === "number" ? /^\d+$/ : /^\d+(\.\d{1,2})?$/
        const value = item.value
        if (value && (!pattern.test(value) || Number(value) < item.min || Number(value) > item.max)) {
          return tip(item.label + "请填 " + item.min + " 至 " + item.max + (item.type === "number" ? " 的整数" : "，最多两位小数"))
        }
        payload[item.key] = value ? Number(value) : null
      } else {
        payload[item.key] = item.choices ? item.value : item.value.trim()
      }
    }
    this.revision = {}
    this.setData({ isSavingHealthProfile: true })
    try {
      const profile = result(await api.updateHealthProfile(payload))
      this.setHealth({ age: this.data.user.age || null, ...payload, ...profile })
      tip("健康档案已保存")
    } catch (error) {
      tip(error.message || "保存失败，请重试")
    } finally {
      this.setData({ isSavingHealthProfile: false })
    }
  },
  openLegalDocument(event) {
    wx.navigateTo({ url: "/pages/legal/index?type=" + event.currentTarget.dataset.type })
  },
  openConsentCenter() {
    wx.navigateTo({ url: "/pages/consent/index?review=1" })
  },
  openDataRights() {
    wx.navigateTo({ url: "/pages/data-rights/index" })
  }
})
