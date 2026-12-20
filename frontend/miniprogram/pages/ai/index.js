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
  health_profiles: "健康档案", daily_records: "每日记录", vital_records: "血压血糖",
  report_indicators: "报告指标", health_alerts: "健康提醒", food_items: "食物库",
  announcements: "公告", health_knowledge: "健康知识"
}

function mapMessage(item, hits) {
  let text = item.content
  if (item.role === "assistant") {
    if (hits && hits.length) {
      text = hits.map(hit => (positions[hit.position] || "资料") + " · " +
        (sources[hit.source] || hit.source) + "\n" + hit.content).join("\n\n")
    } else {
      // 历史消息只返回拼接的正文。
      text = text.replace(/^\d+\. (first|last|random) \| (\w+)#[^|\n]*\| /gm,
        (_, pos, source) => positions[pos] + " · " + (sources[source] || source) + "\n")
    }
  }
  return { id: item.id, role: item.role, time: messageTime(item.created_at), text }
}

function result(response) {
  if (!response || response.code !== 0 || !response.data) throw new Error()
  return response.data
}

Page({
  data: {
    currentConversationId: null, isSending: false, isOpening: false,
    currentQuestion: "", draftText: "", messages: [], chatRecords: [],
    quickQuestions: ["晚饭怎么吃", "血压偏高怎么办", "报告异常怎么看"],
    riskSummary: [], contextHint: "", historyHint: "", lastId: ""
  },
  onLoad() {
    api.getQuickQuestions().then(response => {
      if (response.code === 0 && response.data.length) this.setData({ quickQuestions: response.data })
    }).catch(() => {})
    this.loadConversations(true)
  },
  async onShow() {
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
  async loadConversations(initial = false) {
    const request = this.historyRequest = {}
    this.setData({ historyHint: "正在加载…" })
    try {
      const { items } = result(await api.getAiConversations())
      if (request !== this.historyRequest) return
      this.setData({
        chatRecords: items.map(item => ({
          id: item.id, title: item.title, time: (item.updated_at || "").slice(5, 10) + " " + messageTime(item.updated_at),
          desc: item.last_message ? item.last_message.replace(/^\d+\. \w+ \| [^|]+\| /, "").slice(0, 48) : "暂无消息"
        })),
        historyHint: items.length ? "" : "暂无对话"
      })
      if (initial && items.length && !this.selected && !this.data.draftText) this.openConversation(items[0].id)
    } catch (_) {
      if (request === this.historyRequest) this.setData({ historyHint: "记录加载失败，请点击刷新" })
    }
  },
  refreshHistory() {
    this.loadConversations()
  },
  async openConversation(id) {
    if (this.data.isSending || !id) return
    this.selected = true
    const request = this.openRequest = {}
    this.setData({ isOpening: true })
    try {
      const rows = result(await api.getAiMessages(id))
      if (request !== this.openRequest) return
      const messages = rows.filter(row => ["user", "assistant"].includes(row.role)).map(row => mapMessage(row))
      this.setData({ currentConversationId: id, messages, currentQuestion: "",
        lastId: messages.length ? "msg-" + messages[messages.length - 1].id : "" })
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
    this.openConversation(id)
    wx.pageScrollTo({ scrollTop: 0 })
  },
  createNewConversation() {
    if (this.data.isSending) return
    this.selected = true
    this.openRequest = null
    // 第一条消息发送时再创建，避免反复点击留下空会话。
    this.setData({ currentConversationId: null, currentQuestion: "", messages: [], lastId: "", isOpening: false })
  },
  chooseQuestion(event) {
    if (this.data.draftText.trim()) return wx.showToast({ title: "请先发送或清空输入框", icon: "none" })
    return this.sendQuestion(event.currentTarget.dataset.question, "quick_question")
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
    this.selected = true
    const previous = this.data.messages
    const date = todayText()
    this.setData({ isSending: true, draftText: "", currentQuestion: content, lastId: "msg-wait",
      messages: previous.concat([
        { id: "pending", role: "user", time: "刚刚", text: content },
        { id: "wait", role: "assistant", time: "刚刚", text: "正在查找演示资料…" }
      ]) })
    try {
      let id = this.data.currentConversationId
      if (!id) {
        const created = result(await api.createAiConversation({
          title: Array.from(content).slice(0, 100).join(""), source, related_date: date
        }))
        id = created.conversation_id
        if (!id) throw new Error()
        this.setData({ currentConversationId: id })
      }
      const reply = result(await api.sendAiMessage(id, { content, use_daily_context: true, related_date: date }))
      const assistant = mapMessage(reply.assistant_message, reply.retrieval && reply.retrieval.items)
      this.setData({ messages: previous.concat([mapMessage(reply.user_message), assistant]), lastId: "msg-" + assistant.id })
      this.loadConversations()
    } catch (_) {
      this.setData({ messages: previous, draftText: content, currentQuestion: "", lastId: "" })
      wx.showToast({ title: "未收到回复，问题已保留", icon: "none" })
    } finally {
      this.setData({ isSending: false })
    }
  }
})
