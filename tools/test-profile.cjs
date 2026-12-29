// 在 backend 运行 ../.venv/Scripts/python.exe -B -c "import subprocess; subprocess.run(['node', '../tools/test-profile.cjs'], check=True)"
const assert = require("node:assert/strict")
const fs = require("node:fs")
const path = require("node:path")
const root = path.join(__dirname, "../frontend/miniprogram/pages")
const ok = data => ({ code: 0, data })
const event = (value, field, index) => ({ detail: { value }, currentTarget: { dataset: { field, index } } })
const tick = () => new Promise(resolve => setImmediate(resolve))
const wx = { showToast() {}, setNavigationBarTitle() {}, switchTab() {}, navigateBack() {}, reLaunch() {} }

function page(name, api = {}) {
  const file = path.join(root, name, "index")
  let p
  const load = new Function("Page", "wx", "require", fs.readFileSync(file + ".js", "utf8"))
  load(config => { p = config }, wx, id => {
    assert.equal(id, "../../services/api")
    return api
  })
  p.setData = patch => {
    for (const [key, value] of Object.entries(patch)) {
      const [field, sub] = key.split(".")
      if (sub) p.data[field][sub] = value
      else p.data[field] = value
    }
  }
  const markup = fs.readFileSync(file + ".wxml", "utf8")
  for (const [, handler] of markup.matchAll(/(?:bind|catch)\w+="(\w+)"/g)) {
    assert.equal(typeof p[handler], "function", name + "." + handler)
  }
  const tags = []
  for (const [tag, closing, type] of markup.matchAll(/<(\/?)([\w-]+)\b[^>]*>/g)) {
    if (closing) assert.equal(tags.pop(), type, name + " 标签")
    else if (!tag.endsWith("/>")) tags.push(type)
  }
  assert.deepEqual(tags, [])
  return p
}

async function mineTest() {
  const user = { id: 5, nickname: "小张", phone: "13812345678" }
  const health = { age: 60, chronic_types: ["hyperlipidemia"], weight_kg: 65 }
  const writes = []
  const api = {
    getMineProfile: async () => ok({ user, health_profile: health }),
    updateMineProfile: async patch => { writes.push(patch); return ok({ ...user, ...patch }) },
    updateHealthProfile: async patch => { writes.push(patch); return ok({ ...health, ...patch }) },
    uploadMineAvatar: async () => ({ code: 1 }),
    updateSettings: async () => ({ code: 1 })
  }
  const p = page("mine", api)
  await p.loadMineData()
  assert.equal(p.data.user.phone, "138****5678")
  assert(!JSON.stringify(p.data).includes(user.phone))
  p.editUserField(event("新名字", "nickname"))
  assert(p.data.isProfileDirty)
  p.editUserField(event("小张", "nickname"))
  assert(!p.data.isProfileDirty)
  p.editUserField(event("新名字", "nickname"))
  p.chooseAvatar({ detail: { avatarUrl: "wxfile://tmp" } })
  await Promise.all([p.saveUserProfile(), p.saveUserProfile()])
  assert.deepEqual(writes, [{ nickname: "新名字" }])
  assert(p.data.isProfileDirty)
  api.uploadMineAvatar = async () => ok({ avatar_url: "saved.png" })
  await p.saveUserProfile()
  assert.equal(p.data.user.avatarUrl, "saved.png")
  assert(!p.data.isProfileDirty)
  p.editUserField(event("138****5678", "phone"))
  await p.saveUserProfile()
  assert.equal(writes.length, 1)
  p.editUserField(event("13900001111", "phone"))
  await p.saveUserProfile()
  assert.equal(p.data.user.phone, "139****1111")
  assert.equal(p.data.profileForm.phone, "")
  p.editProfileItem(event("-22", null, 3))
  await p.saveHealthProfile()
  assert.equal(writes.length, 2)
  p.editProfileItem(event("65.00", null, 3))
  assert(!p.data.isHealthProfileDirty)
  p.editProfileItem(event("61", null, 1))
  await p.saveHealthProfile()
  assert.deepEqual(writes.at(-1), { age: 61 })
  assert.deepEqual(p.data.profileItems[5].value, ["hyperlipidemia"])
  p.editProfileItem(event(["diabetes"], null, 5))
  await p.saveHealthProfile()
  assert.deepEqual(writes.at(-1), { chronic_types: ["diabetes"] })
  assert(!p.data.isHealthProfileDirty)
  let resolveOld
  api.getMineProfile = () => new Promise(resolve => { resolveOld = resolve })
  const pending = p.loadMineData()
  p.editUserField(event("最新昵称", "nickname"))
  await p.saveUserProfile()
  resolveOld(ok({ user, health_profile: health }))
  await pending
  assert.equal(p.data.user.name, "最新昵称")
  p.data.settingValues = { alert_push_enabled: false }
  await p.saveSettings(event(true, "alert_push_enabled"))
  assert.equal(p.data.settingValues.alert_push_enabled, false)
}

async function consentTest() {
  const legal = page("legal")
  legal.onLoad({ type: "agreement" })
  assert.equal(legal.data.title, "用户服务协议")
  for (const optional of [false, true]) {
    const actions = []
    const p = page("consent", {
      getConsents: async () => ok({ required_complete: false }),
      acceptConsents: async () => { actions.push("accept"); return ok({ required_complete: true }) },
      updateMineProfile: async () => { actions.push("name"); return ok({}) },
      uploadMineAvatar: async () => { actions.push("avatar"); return ok({}) }
    })
    await p.onLoad()
    if (optional) {
      p.editNickname(event("小何"))
      p.chooseAvatar({ detail: { avatarUrl: "local" } })
    }
    p.changeConsent(event(["privacy", "health"]))
    await p.submitConsent()
    assert.equal(actions.length, 0)
    p.changeConsent(event(["agreement", "privacy", "health"]))
    await Promise.all([p.submitConsent(), p.submitConsent()])
    assert.deepEqual(actions, optional ? ["accept", "name", "avatar"] : ["accept"])
  }
}

async function rightsTest() {
  let write, share, removed
  wx.env = { USER_DATA_PATH: "mock" }
  wx.canIUse = () => true
  wx.getFileSystemManager = () => ({ writeFile: args => { write = args }, unlink: args => { removed = args.filePath } })
  wx.shareFileMessage = args => { share = args }
  const p = page("data-rights", {
    getConsents: async () => ok({ required_complete: true }),
    withdrawHealthConsent: async () => ok({ required_complete: false }),
    exportMyData: async () => ok({ data: {account:{id:1}}, counts: { account: 1 }, generated_at: "2026-08-23T00:00:00Z" })
  })
  await p.onShow()
  wx.pageScrollTo = () => {}
  await p.exportData()
  assert(!write && !share && p.data.previewReady)
  p.cancelExport()
  assert(!p.data.previewReady && !p.exportJSON && !write && !share)
  await p.exportData()
  const exporting = p.shareData()
  await tick()
  assert(p.data.isExporting)
  write.success()
  await tick()
  assert(p.data.isExporting)
  share.fail({ errMsg: "cancel" })
  await exporting
  assert.equal(removed, write.filePath)
  assert(!p.data.isExporting)
  await p.withdrawConsentConfirmed()
  assert(!p.data.consentComplete)
}

async function aiTest() {
  const requests = {}
  let sent = 0
  const api = {
    getAiMessages: id => new Promise(resolve => { requests[id] = resolve }),
    getAiConversations: async () => ok({ items: [{ id: 1, title: "旧会话" }], deepseek_configured:true }),
    sendAiMessage: async () => {
      sent++
      return ok({ user_message: { id: 3, role: "user", content: "问题" },
        assistant_message: { id: 4, role: "assistant", content: "原文" }, provider_status:"ok", retrieval: { mode:"deepseek", items:[] } })
    }
  }
  const p = page("ai", api)
  await p.loadConversations()
  const a = p.openConversation(1)
  const b = p.openConversation(2)
  requests[2](ok([]))
  requests[1](ok([{ id: 1, role: "user", content: "旧问题" }]))
  await Promise.all([a, b])
  assert.equal(p.data.currentConversationId, 2)
  await Promise.all([p.sendQuestion("问题"), p.sendQuestion("重复")])
  await tick()
  assert.equal(sent, 1)
  assert.equal(p.data.currentConversationId, 2)
  assert.equal(p.data.messages.length, 2)
  assert.equal(p.data.messages[1].text, "原文")
  api.sendAiMessage = async () => ({ code: 50301, message:"DeepSeek 暂不可用" })
  await p.sendQuestion("重试")
  assert.equal(p.data.draftText, "重试")
  assert.equal(p.data.messages.length, 2)
  assert.match(p.data.sendError,/DeepSeek 暂不可用/)
  api.sendAiMessage = async () => ok({assistant_message:{content:"本地替代"},retrieval:{mode:"local_fallback"}})
  await p.sendCurrentQuestion()
  assert.equal(p.data.messages.length,2)
  assert.equal(p.data.draftText,"重试")
  api.getAiConversations = async () => ok({items:[],deepseek_configured:false})
  await p.loadConversations()
  assert.equal(p.data.cloudReady,false)
  api.getAiConversations = async () => ok({items:[],deepseek_configured:true})
  await p.loadConversations()
  assert.equal(p.data.cloudReady,true)
  const delivered=[]
  api.sendAiMessage=async (id,payload)=>{
    delivered.push(payload)
    return ok({provider_status:"ok",user_message:{id:5,role:"user",content:payload.content},
      assistant_message:{id:6,role:"assistant",content:"本次 54 Tokens"},
      retrieval:{items:[],mode:"deepseek"}})
  }
  p.setPrivate({detail:{value:false}})
  await p.sendQuestion("150克米饭热量")
  assert.equal(p.data.sendError,"")
  assert.doesNotMatch(p.data.messages.at(-1).text,/54 Tokens/)
  await p.sendQuestion("第二条")
  assert.equal(delivered[0].cloud_consent,true)
  assert.equal(delivered[0].use_daily_context,false)
  assert.equal(delivered[1].cloud_consent,true)
  assert.deepEqual(delivered[1].context_ids,[6])
  p.setPrivate({detail:{value:true}})
  await p.sendQuestion("修改资料范围")
  assert.deepEqual(delivered[2].context_ids,[])
  assert.equal(delivered[2].use_daily_context,true)
  assert.ok(delivered.every(request=>request.cloud_consent===true))
  assert.equal(p.localOnly,undefined)
}

async function run() {
  for (const test of [mineTest, consentTest, rightsTest, aiTest]) {
    await test()
    console.log("PASS", test.name)
  }
}
run().catch(error => { console.error(error); process.exitCode = 1 })
