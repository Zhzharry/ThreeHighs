// Node + WeChat WXML compiler. Checks render trees and late callbacks, not GPU pixels.
const assert = require("node:assert/strict")
const { test } = require("node:test")
const fs = require("node:fs")
const path = require("node:path")
const vm = require("node:vm")
const { execFileSync } = require("node:child_process")
const root = path.resolve(__dirname, "../frontend/miniprogram")
const wcc = path.join(process.env.WX_COMPILER || "D:/program/tool/微信web开发者工具/code/package.nw/node_modules/wcc-exec", "wcc.exe")
const compile = { skip: !fs.existsSync(wcc) && "本机没有微信 WXML 编译器" }
const read = file => fs.readFileSync(path.join(root, file), "utf8")
const ok = data => ({ code: 0, data })

function mount(name, api = {}, wx = {}, echarts = {}) {
  let page
  const load = new Function("Page", "require", "wx", read("pages/" + name + "/index.js"))
  load(p => { page = p }, file => file.endsWith("echarts") ? echarts : file.endsWith("api") ? api : {}, wx)
  page.setData = (patch, done) => { Object.assign(page.data, patch); done?.() }
  return page
}

function template(name) {
  const file = "./pages/" + name + "/index.wxml"
  const ctx = { window: {}, console: { log(err) { throw err } } }
  vm.runInNewContext(execFileSync(wcc, [file], { cwd: root, encoding: "utf8", windowsHide: true }), ctx)
  const render = ctx.$gwx(file)
  const collect = node => typeof node === "string" ? [node] : [node.tag, ...(node.children || []).flatMap(collect)]
  return page => collect(render(structuredClone(page.data))).join(" ")
}

test("趋势初始化回调在切走后失效，重进只创建一个实例", () => {
  const pending = []
  let created = 0, disposed = 0
  const page = mount("daily", {}, {}, { init() {
    created++
    return { setOption() {}, dispose() { disposed++ } }
  } })
  const canvas = { setChart() {} }
  page.selectComponent = () => ({ init: fn => pending.push(fn) })
  page.setData({ activePanel: "trend", consentState: "ready", trendLoading: false })
  page.initTrendChart()
  assert.equal(pending.length, 0)
  page.setData({ trendPoints: [{date:"2026-01-01", systolic_pressure:118}] })
  page.initTrendChart()
  page.initTrendChart()
  assert.equal(pending.length, 1)
  page.onHide()
  page.setData({ consentState: "ready" })
  page.initTrendChart()
  pending[0](canvas, 300, 240, 2)
  assert.equal(created, 0)
  pending[1](canvas, 300, 240, 2)
  assert.equal(created, 1)
  assert.equal(page.data.chartReady, true)
  page.onHide()
  page.onUnload()
  assert.equal(disposed, 1)
})

test("每日记录的加载、空数据、错误及隐藏状态不挂载画布", compile, () => {
  const page = mount("daily")
  const render = template("daily")
  page.setData({ activePanel: "trend", consentState: "ready" })
  assert.doesNotMatch(render(page), /wx-ec-canvas/)
  page.setData({ trendLoading: false })
  assert.doesNotMatch(render(page), /wx-ec-canvas/)
  page.setData({ trendPoints: [{ date: "2026-01-01" }], trendError: "出错" })
  assert.doesNotMatch(render(page), /wx-ec-canvas/)
  page.setData({ trendError: "" })
  assert.match(render(page), /wx-ec-canvas/)
  page.onHide()
  assert.doesNotMatch(render(page), /wx-ec-canvas/)
})

test("切页卸载组件后忽略延迟的画布查询，节点消失时不抛错", () => {
  let config, finish
  const wx = {
    getSystemInfoSync: () => ({ SDKVersion: "3.6.0", pixelRatio: 2 }),
    createSelectorQuery: () => ({
      in() { return this }, select() { return this }, fields() { return this },
      exec(callback) { finish = callback }
    })
  }
  const source = read("ec-canvas/ec-canvas.js").replace(/^import .*$/gm, "")
  vm.runInNewContext(source, { Component(c) { config = c }, wx })
  const instance = { data: { ...config.data }, ...config.methods }
  instance.init(() => assert.fail("无可用画布"))
  finish([null])
  instance.init(() => assert.fail("已卸载的画布不应初始化"))
  config.detached.call(instance)
  finish([{ node: { getContext() { assert.fail("不应使用旧节点") } }, width:300, height:240 }])
  assert.equal(instance.canvasNode, null)
})

test("AI 首屏、长对话展开、切页后收到回复不滚动当前页", compile, async () => {
  const render = template("ai")
  const scroll = []
  let complete
  const api = {
    getAiContextToday: async () => ok({risk_cards: []}),
    getAiConversations: async () => ok({items: [], deepseek_configured: true}),
    getAiMessages: async () => ok(Array.from({ length: 24 }, (_, i) => ({
      id: i + 1, role: i % 2 ? "assistant" : "user", content: "第" + (i + 1) + "条"
    }))),
    sendAiMessage: () => new Promise(resolve => { complete = resolve })
  }
  const page = mount("ai", api, { pageScrollTo: options => scroll.push(options.selector) })
  await page.onShow()
  await page.loadConversations()
  assert.match(render(page), /健康助手.*对话记录.*今天想了解什么.*今天血压是多少.*结合个人记录.*DeepSeek.*wx-input.*发送/)
  assert.doesNotMatch(render(page), /wx-scroll-view|wx-canvas/)
  await page.openConversation(7, true)
  assert.match(render(page), /查看更早的消息.*第23条.*第24条/)
  assert.doesNotMatch(render(page), /第22条/)
  page.showEarlier()
  assert.match(render(page), /第13条.*第24条/)
  page.setPrivate({ detail: { value: false } })
  assert.doesNotMatch(render(page), /仅本地|开启智能对话|本地问答/)
  assert.match(render(page), /DeepSeek 智能对话/)
  const send = page.sendQuestion("150克米饭热量")
  assert.equal(page.data.cloudReady, true)
  assert.match(render(page), /DeepSeek 正在回答/)
  page.onHide()
  complete(ok({provider_status:"ok",user_message:{id:25,role:"user",content:"150克米饭热量"},
    assistant_message:{id:26,role:"assistant",content:"DeepSeek 解读 · 本次 54 Tokens · 仅供核对\n米饭热量\n\n原始依据\n食物详情"},retrieval:{mode:"deepseek"}}))
  await send
  assert.deepEqual(scroll, ["#chat-panel", "#msg-pending"])
  await page.onShow()
  assert.match(render(page), /DeepSeek · AI 生成.*米饭热量.*查看依据/)
  assert.doesNotMatch(render(page), /54 Tokens|食物详情/)
  page.toggleEvidence({currentTarget:{dataset:{id:26}}})
  assert.match(render(page), /食物详情/)
  await page.toggleHistory()
  assert.match(render(page), /返回聊天.*暂无对话/)
  assert.doesNotMatch(render(page), /wx-input/)
  page.createNewConversation()
  assert.doesNotMatch(render(page), /查看更早的消息|第24条|54 Tokens/)
})

test("首次快捷提问先填入草稿，授权撤回后丢弃迟到的回复", compile, async () => {
  const render = template("ai")
  let revoke, done
  const api = {
    getQuickQuestions:async () => ok([]),
    onConsentLost:fn => { revoke=fn; return () => {revoke=null} },
    getAiConversations:async () => ok({items:[{id:1,title:"旧会话",last_message:"DeepSeek 解读 · 本次 54 Tokens · 仅供核对\n旧回复"}],deepseek_configured:true}),
    sendAiMessage:() => new Promise(resolve => {done=resolve})
  }
  const page = mount("ai",api)
  page.onLoad()
  await page.loadConversations()
  assert.equal(page.data.currentConversationId,null)
  assert.equal(page.data.chatRecords[0].desc,"旧回复")
  page.chooseQuestion({currentTarget:{dataset:{question:"今天血压是多少"}}})
  assert.equal(page.data.draftText,"今天血压是多少")
  assert.equal(page.data.privateContext,false)
  page.setPrivate({detail:{value:true}})
  page.setData({currentConversationId:1})
  const pending=page.sendCurrentQuestion()
  revoke()
  done(ok({user_message:{id:2,role:"user",content:"测试问题"},assistant_message:{id:3,role:"assistant",content:"已撤回的内容"},retrieval:{mode:"deepseek"}}))
  await pending
  assert.equal(page.data.cloudReady,false)
  assert.deepEqual(page.data.messages,[])
  assert.deepEqual(page.data.chatRecords,[])
  assert.doesNotMatch(render(page), /已撤回的内容|旧回复|Tokens/)
  page.onUnload()
  assert.equal(revoke,null)
})

test("查血压时可检查授权，调整设置保留原问题，已有草稿不会被覆盖", compile, async () => {
  const render = template("ai")
  const page = mount("ai",{
    getAiConversations:async () => ok({items:[],deepseek_configured:true}),
    sendAiMessage:async (id,payload) => ok({
      user_message:{id:2,role:"user",content:payload.content},
      assistant_message:{id:3,role:"assistant",content:"请开启“结合个人记录”。"},
      provider_status:"ok", retrieval:{mode:"deepseek",items:[]}
    })
  })
  await page.loadConversations()
  page.setData({currentConversationId:1})
  page.chooseQuestion({currentTarget:{dataset:{question:"今天血压是多少"}}})
  assert.equal(page.data.draftText,"今天血压是多少")
  assert.equal(page.data.privateContext,false)
  await page.sendCurrentQuestion()
  assert.match(render(page), /调整设置后再问/)
  page.reviewSettings({currentTarget:{dataset:{id:3}}})
  assert.equal(page.data.draftText,"今天血压是多少")
  assert.equal(page.data.settingsOpen,true)
  page.editDraftText({detail:{value:"已输入的内容"}})
  page.reviewSettings({currentTarget:{dataset:{id:3}}})
  assert.equal(page.data.draftText,"已输入的内容")
})
