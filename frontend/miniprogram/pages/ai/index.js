const api = require("../../services/api")

function pad(value) {
  return String(value).padStart(2, "0")
}

function todayText() {
  const date = new Date()
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`
}

function messageTime(value) {
  if (!value) return "刚刚"
  return value.slice(11, 16) || "刚刚"
}

const positions = { first: "首条", last: "末条", random: "随机条" }
const sources = {
  health_readings:"三高测量", workouts:"训练记录", body_measurements:"体测", meal_records:"饮食记录", nutrition_catalogue:"食物成分表",
  health_profiles: "健康档案", daily_records: "每日记录", vital_records: "血压血糖",
  report_indicators: "报告指标", health_alerts: "健康提醒", food_items: "食物库",
  announcements: "公告", health_knowledge: "健康知识"
}

function cleanAnswer(value) {
  return (value || "").replace(/^(.*?)(?: · )?本次\s*\d+\s*Tokens?\b/i, "$1")
    .replace(/^DeepSeek 解读 · (仅供核对|结合记录|仅公开资料)\r?\n/, "")
}

function mapMessage(item, hits, mode) {
  const message = formatMessage(item, hits, mode)
  message.toDaily = item.role === "assistant" && message.text.includes("每日记录")
  message.needsRecords = item.role === "assistant" && message.text.includes("结合个人记录")
  return message
}

function formatMessage(item, hits, mode) {
  let text = item.content || ""
  let modeLabel = ""
  if (item.role === "assistant") {
    if (item.mode === "deepseek" || /^DeepSeek 解读 · /.test(text)) mode = "deepseek"
    text = cleanAnswer(text)
    if (mode === "deepseek") {
      const [answer, evidence] = text.split("\n\n原始依据\n")
      return {id:item.id,role:item.role,time:messageTime(item.created_at),text:answer,
        evidence:item.evidence || evidence || "",modeLabel:"DeepSeek · AI 生成"}
    }
    if (mode === "local_fallback" || /^智能(回复无法核实|对话暂时不可用)/.test(text)) {
      return {id:item.id,role:item.role,time:messageTime(item.created_at),text,modeLabel:"本地回答"}
    }
    if (mode === "local_tools") {
      return {id:item.id,role:item.role,time:messageTime(item.created_at),text,modeLabel:"本地回答"}
    }
    const ranked = mode === "local_ranked" || /^相关资料 1 · |^1\. (?:relevant|ranked|rank_\d+) \| /m.test(text)
    modeLabel = "本地回答"
    if (ranked && text.startsWith("相关资料 1 · ")) {
      modeLabel = "本地资料"
      text = text.replace(/相关资料 \d+ · /g,"")
      return { id:item.id, role:item.role, time:messageTime(item.created_at), text, modeLabel }
    }
    if (Array.isArray(hits) && hits.length) {
      text = hits.map((hit, i) => {
        const label = ranked ? `相关资料 ${i + 1}` : positions[hit.position] || "资料"
        return `${label} · ${sources[hit.source] || hit.source || "资料库"}\n${hit.content || ""}`
      }).join("\n\n")
    } else {
      text = text.replace(/^(\d+)\. (first|last|random|relevant|ranked|rank_\d+) \| (\w+)#[^|\n]*\| /gm,
        (_, i, pos, source) => `${positions[pos] || "相关资料 " + i} · ${sources[source] || source}\n`)
    }
  }
  return { id: item.id, role: item.role, time: messageTime(item.created_at), text, modeLabel }
}

function result(response) {
  if (!response || response.code !== 0 || !response.data) throw new Error()
  return response.data
}

Page({
  data: {
    currentConversationId: null, isSending: false, isOpening: false,
    currentQuestion: "", draftText: "", messages: [], chatRecords: [],
    cloudReady:false, cloud:false, privateContext:true, messageStart:0,
    showHistory:false, showContext:false, settingsOpen:true, cloudChoice:false,
    quickQuestions: ["今天血压是多少", "报告有哪些异常", "最近的训练容量", "150克米饭热量"],
    riskSummary: [], contextHint: "", historyHint: ""
  },
  onLoad() {
    this.stopConsent = api.onConsentLost?.(() => {
      this.cancelRequests()
      this.setData({
        cloud:false, cloudChoice:false, cloudReady:false, privateContext:false, settingsOpen:true,
        currentConversationId:null, currentQuestion:"", messages:[], messageStart:0, draftText:"",
        riskSummary:[], mealDraft:null, chatRecords:[], showContext:false, showHistory:false,
        isSending:false, isOpening:false
      })
    })
    api.getQuickQuestions().then(response => {
      if (response.code === 0 && response.data.length) this.setData({ quickQuestions: response.data })
    }).catch(() => {})
    this.loadConversations()
  },
  onShow() {
    this.visible = true
    if (this.data.showContext && !this.data.messages.length && !this.data.showHistory) return this.loadToday()
  },
  toggleToday() {
    this.setData({ showContext: !this.data.showContext })
    if (this.data.showContext && !this.data.messages.length && !this.data.showHistory) return this.loadToday()
  },
  async loadToday() {
    const request = this.contextRequest = {}
    this.setData({ riskSummary: [], contextHint: "正在读取今日记录…" })
    try {
      const context = result(await api.getAiContextToday(todayText()))
      if (request !== this.contextRequest) return
      const cards = context.risk_cards.filter(card => card.value != null && !["", "None", "null"].includes(card.value))
      this.setData({
        riskSummary: cards.map(card => ({ ...card, status: ({ high: "高风险", medium: "中风险", low: "低风险" })[card.level] || "未评级" })),
        contextHint: cards.length ? "" : "暂无今日指标"
      })
    } catch (_) {
      if (request === this.contextRequest) this.setData({ contextHint: "今日指标暂不可用，请检查网络和健康数据授权。" })
    }
  },
  onHide() {
    this.visible = false
    this.contextRequest = null
  },
  cancelRequests() {
    this.cloudIds = []
    this.contextRequest = this.openRequest = this.historyRequest = this.sendRequest = null
  },
  onUnload() {
    this.stopConsent?.()
    this.visible = false
    this.cancelRequests()
  },
  showEarlier() {
    this.setData({ messageStart: Math.max(0, this.data.messageStart - 10) })
  },
  scrollToMessage(id) {
    if (this.visible && this.data.messages.some(m => m.id === id)) {
      wx.pageScrollTo({ selector: "#msg-" + id, duration: 0 })
    }
  },
  nextHistory(){this.loadConversations(this.data.historyPage+1)},
  toggleHistory() {
    if (this.data.isSending || this.data.isOpening) return
    this.setData({ showHistory: !this.data.showHistory })
    if (this.data.showHistory) return this.loadConversations()
  },
  toggleSettings() {
    this.setData({ settingsOpen: !this.data.settingsOpen })
  },
  localOnly() {
    this.setCloud({detail:{value:false}})
  },
  enableCloud() {
    this.setCloud({detail:{value:true}})
  },
  setCloud(e) {
    const cloud = e.detail.value === true
    if (this.data.isSending || this.data.isOpening || (cloud && !this.data.cloudReady)) return
    this.cloudIds = []
    this.setData({cloud, cloudChoice:true, settingsOpen:cloud, privateContext:cloud ? false : this.data.privateContext})
  },
  setPrivate(e) {
    if (this.data.isSending || this.data.isOpening) return
    this.cloudIds = []
    this.setData({privateContext:e.detail.value === true})
  },
  toggleEvidence(event) {
    const id = event.currentTarget.dataset.id
    this.setData({messages:this.data.messages.map(m => m.id === id ? {...m, expanded:!m.expanded} : m)})
  },
  reviewSettings(event) {
    const index = this.data.messages.findIndex(m => m.id === event.currentTarget.dataset.id)
    const previous = this.data.messages[index-1]
    const draftText = this.data.draftText || (previous?.role === "user" ? previous.text : "")
    this.setData({settingsOpen:true, draftText}, () => {
      if (this.visible) wx.pageScrollTo({selector:"#chat-mode",duration:150})
    })
  },
  goDaily() {
    wx.switchTab({url:"/pages/daily/index"})
  },
  openDraft(){
    const draft=this.data.mealDraft
    if(!draft)return
    wx.switchTab({url:"/pages/daily/index",success:()=>{
      const pages=getCurrentPages()
      pages[pages.length-1].receiveMeal?.(draft)
    }})
  },
  async loadConversations(page=1) {
    const request = this.historyRequest = {}
    this.setData({ historyHint: "正在加载…" })
    try {
      const { items,total,page_size,deepseek_configured } = result(await api.getAiConversations(page))
      if (request !== this.historyRequest) return
      if (!deepseek_configured) this.cloudIds = []
      this.setData({
        cloudReady:deepseek_configured===true,
        ...(deepseek_configured===true?{}:{cloud:false}),
        historyPage:page,moreHistory:total>page*page_size,
        chatRecords:(page===1?[]:this.data.chatRecords).concat(items.map(item => ({
          id: item.id, title: item.title, time: (item.updated_at || "").slice(5, 10) + " " + messageTime(item.updated_at),
          desc: item.last_message ? cleanAnswer(item.last_message).replace(/^\d+\. \w+ \| [^|]+\| /, "").slice(0, 48) : "暂无消息"
        }))),
        historyHint: items.length ? "" : "暂无对话"
      })
    } catch (_) {
      if (request === this.historyRequest) this.setData({ historyHint: "记录加载失败，请点击刷新" })
    }
  },
  refreshHistory() {
    this.loadConversations()
  },
  async openConversation(id, fromHistory = false) {
    if (this.data.isSending || !id) return
    const request = this.openRequest = {}
    this.setData({ isOpening: true })
    try {
      const rows = result(await api.getAiMessages(id))
      if (request !== this.openRequest) return
      const messages = rows.filter(row => ["user", "assistant"].includes(row.role)).map(row => mapMessage(row))
      this.cloudIds = []
      this.setData({ showHistory:false, mealDraft:null, currentConversationId: id, messages, currentQuestion: "",
        messageStart: Math.max(0, messages.length - 2) }, () => {
        if (fromHistory && this.visible && request === this.openRequest) {
          wx.pageScrollTo({ selector: "#chat-panel", duration: 0 })
        }
      })
    } catch (_) {
      if (request === this.openRequest) wx.showToast({ title: "对话加载失败，请重试", icon: "none" })
    } finally {
      if (request === this.openRequest) this.setData({ isOpening: false })
    }
  },
  openConversationFromHistory(event) {
    const id = event.currentTarget.dataset.id
    if (this.data.isSending) return wx.showToast({ title: "请等待回复后切换", icon: "none" })
    if (this.data.draftText.trim() && id !== this.data.currentConversationId) {
      return wx.showToast({ title: "请先发送或清空输入框", icon: "none" })
    }
    return this.openConversation(id, true)
  },
  createNewConversation() {
    if (this.data.isSending) return
    this.openRequest = null
    // 第一条消息发送时再创建，避免反复点击留下空会话。
    this.cloudIds = []
    this.setData({ mealDraft:null,showHistory:false,currentConversationId: null, currentQuestion: "", messages: [], messageStart: 0, isOpening: false })
  },
  chooseQuestion(event) {
    const question = event.currentTarget.dataset.question
    const needsRecord = !this.data.privateContext && /血压|报告|训练/.test(question)
    if (((!this.data.cloudChoice && this.data.cloudReady) || needsRecord) && !this.data.draftText.trim()) {
      this.setData({draftText:question,settingsOpen:true}, () => {
        if (this.visible) wx.pageScrollTo({selector:"#chat-mode",duration:150})
      })
      return
    }
    if (this.data.draftText.trim()) return wx.showToast({ title: "请先发送或清空输入框", icon: "none" })
    return this.sendQuestion(question, "quick_question")
  },
  editDraftText(event) {
    if (!this.data.isSending) this.setData({ draftText: event.detail.value })
  },
  sendCurrentQuestion() {
    return this.sendQuestion(this.data.draftText)
  },
  async sendQuestion(question, source = "manual") {
    const content = String(question || "").trim()
    if (this.data.isSending || this.data.isOpening || !content) return
    const ticket = this.sendRequest = {}
    const previous = this.data.messages
    const cloud=this.data.cloudReady && this.data.cloud===true
    const personal = this.data.privateContext === true
    const ids = cloud ? (this.cloudIds || []).slice(-3) : []
    const date = todayText()
    const start = this.data.messageStart
    this.setData({ isSending: true, mealDraft: null, settingsOpen:false, draftText: "", currentQuestion: content,
      messageStart: Math.max(start, previous.length - 8),
      messages: previous.concat([
        { id: "pending", role: "user", time: "刚刚", text: content },
        { id: "wait", role: "assistant", time: "刚刚", text: cloud ? "正在思考…" : "正在查找资料…" }
      ]) }, () => this.scrollToMessage("pending"))
    try {
      let id = this.data.currentConversationId
      if (!id) {
        const created = result(await api.createAiConversation({
          title: Array.from(content).slice(0, 100).join(""), source, related_date: date
        }))
        if (this.sendRequest !== ticket) return
        id = created.conversation_id
        if (!id) throw new Error()
        this.setData({ currentConversationId: id })
      }
      const reply = result(await api.sendAiMessage(id, {
        content, use_daily_context:personal, related_date:date, retrieval_mode:"relevant",
        ...(cloud ? {cloud_consent:true, context_ids:ids} : {})
      }))
      if (this.sendRequest !== ticket) return
      const assistant = mapMessage(reply.assistant_message, reply.retrieval?.items, reply.retrieval?.mode || reply.mode)
      this.cloudIds = cloud && reply.retrieval?.mode === "deepseek" ? ids.concat(assistant.id).slice(-3) : []
      this.setData({mealDraft:reply.draft||null, messages: previous.concat([mapMessage(reply.user_message), assistant]) },
        () => this.scrollToMessage(assistant.id))
      this.loadConversations()
    } catch (_) {
      if (this.sendRequest !== ticket) return
      this.setData({ messages: previous, draftText: content, currentQuestion: "", messageStart: start })
      wx.showToast({ title: "未收到回复，问题已保留", icon: "none" })
    } finally {
      if (this.sendRequest === ticket) this.setData({ isSending: false })
    }
  }
})
