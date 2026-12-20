// node tools/test-rights.cjs — synthetic records, in-memory wx storage and files.
const assert = require("node:assert/strict")
const { test } = require("node:test")
const fs = require("node:fs")
const path = require("node:path")
const read = (name, ext = "js") => fs.readFileSync(
  path.join(__dirname, "../frontend/miniprogram/pages", name, "index." + ext), "utf8")
const ok = data => ({ code: 0, data })
const base = "https://test.invalid/api/v1"
const current = "fitness:v1:" + base + ":42"
const other = "fitness:v1:" + base + ":43"
const otherEnv = "fitness:v1:https://other.invalid/api/v1:42"
const categories = ["workouts", "workout_plans", "body_measurements", "weight_goals", "energy_logs", "health_readings"]

function setup() {
  const saved = { draft: { weight_kg: 71, note: "local-only" }, favorites: [{ name: "sample" }] }
  const storage = new Map([current, other, otherEnv, "fitness:v1:42"].map(key => [key, structuredClone(saved)]))
  const data = { account: { id: 42 }, ...Object.fromEntries(categories.map(key => [key, []])),
    future_category: [{ note: "private-note" }] }
  const payload = { generated_at: "2026-01-01T00:00:00Z", data,
    counts: Object.fromEntries(Object.entries(data).map(([k,v]) => [k, Array.isArray(v) ? v.length : 1])) }
  const state = { storage, payload, stack: [], confirm: true, writes: [], shares: [], removed: [], tips: [] }
  const api = {
    getRuntimeConfig: () => ({ apiBaseUrl: base }),
    getMineProfile: async () => ok({ user: { id: 42 } }),
    getConsents: async () => ok({ required_complete: true }),
    withdrawHealthConsent: async () => ok({ withdrawn_at: payload.generated_at }),
    exportMyData: async () => ok(payload)
  }
  const wx = {
    canIUse: () => true, pageScrollTo() {}, reLaunch() {},
    env: { USER_DATA_PATH: "mock" },
    getStorageSync: key => structuredClone(storage.get(key)),
    setStorageSync: (key, value) => storage.set(key, structuredClone(value)),
    removeStorageSync: key => storage.delete(key),
    showToast: args => state.tips.push(args.title),
    showModal: args => args.success({ confirm: state.confirm }),
    getFileSystemManager: () => ({
      writeFile(args) {
        state.writes.push(args)
        if (!state.holdWrite) args.success()
      },
      unlink: args => state.removed.push(args.filePath)
    }),
    shareFileMessage(args) {
      state.shares.push(args.filePath)
      if (state.cancelShare) args.fail({ errMsg: "shareFileMessage:fail cancel" })
      else args.success()
    }
  }
  function page(name) {
    let p
    const load = new Function("Page", "wx", "require", "getCurrentPages", read(name))
    load(config => { p = config }, wx, id => id.endsWith("/api") ? api : [], () => state.stack)
    p.route = "pages/" + name + "/index"
    p.setData = patch => Object.assign(p.data, patch)
    p.onLoad()
    return p
  }
  const rights = page("data-rights")
  state.stack.push(rights)
  return Object.assign(state, { rights, api, wx, page })
}

test("范围覆盖六类新数据，预览包含未知键，确认后只分享一次同一份副本", async () => {
  const s = setup(), p = s.rights
  for (const [, handler] of read("data-rights", "wxml").matchAll(/bindtap="(\w+)"/g)) {
    assert.equal(typeof p[handler], "function", handler)
  }
  for (const key of categories) assert.match(p.data.categories.find(c => c.key === key).label, /[\u4e00-\u9fff]/)
  await p.exportData()
  assert.equal(s.writes.length, 0)
  assert.equal(s.shares.length, 0)
  assert.equal(p.data.previewReady, true)
  assert.equal(JSON.stringify(p.data).includes("private-note"), false)
  const shown = p.data.categories
  assert.equal(shown.find(c => c.key === "future_category").label, "future_category")
  assert.deepEqual(Object.fromEntries(shown.map(c => [c.key, c.count])), s.payload.counts)
  s.payload.data.future_category[0].note = "changed"
  await Promise.all([p.shareData(), p.shareData()])
  assert.equal(s.writes.length, 1)
  const file = JSON.parse(s.writes[0].data)
  assert.deepEqual(shown.map(c => c.key).sort(), Object.keys(file.data).sort())
  assert.equal(file.data.future_category[0].note, "private-note")
  assert.deepEqual(s.shares, [s.writes[0].filePath])
  assert.deepEqual(s.removed, s.shares)
  assert.equal(p.exportJSON, null)
})

test("取消预览、撤回或切到后台时不能继续分享，晚到的响应无效", async () => {
  const s = setup(), p = s.rights
  await p.onShow()
  await p.exportData()
  p.cancelExport()
  await p.shareData()
  const pending = p.exportData()
  p.onHide()
  await pending
  assert.equal(p.data.previewReady, false)
  await p.exportData()
  await p.withdrawConsentConfirmed()
  await p.shareData()
  assert.equal(p.data.consentComplete, false)
  assert.equal(s.writes.length, 0)
  assert.equal(s.shares.length, 0)
  assert(s.storage.has(current))
})

test("系统取消分享、写入失败或写入期间离开均回收临时文件", async () => {
  for (const mode of ["cancel", "fail", "hide"]) {
    const s = setup(), p = s.rights
    s.holdWrite = true
    s.cancelShare = mode === "cancel"
    await p.exportData()
    const sharing = p.shareData()
    if (mode === "hide") p.onHide()
    if (mode === "fail") s.writes[0].fail({ errMsg: "write failed" })
    else s.writes[0].success()
    await sharing
    assert.deepEqual(s.removed, [s.writes[0].filePath])
    assert.equal(s.shares.length, mode === "cancel" ? 1 : 0)
    assert.equal(p.data.isExporting, false)
    assert.equal(p.data.previewReady, false)
  }
})

test("运动页在栈时联调清理、延迟保存、卸载与再次恢复", async () => {
  const s = setup(), f = s.page("fitness")
  s.stack.unshift(f)
  f.restore(42)
  assert.equal(f.storageKey, current)
  assert.equal(f.data.draft.note, "local-only")
  let delayed = false
  f.saveDelay = setTimeout(() => { delayed = true; f.persist() }, 0)
  s.api.getMineProfile = () => { throw Error("不需要回查") }
  await s.rights.clearLocalFitness()
  assert.equal(f.data.draft, null)
  assert.deepEqual(f.data.favorites, [])
  f.onUnload()
  await new Promise(resolve => setTimeout(resolve, 5))
  assert.equal(delayed, false)
  assert(!s.storage.has(current))
  assert(s.storage.has(other) && s.storage.has(otherEnv))
  const next = s.page("fitness")
  next.restore(42)
  assert.equal(next.data.draft, null)
  assert.deepEqual(next.data.favorites, [])
})

test("撤回后运动页不在栈，取消不清理，确认只清当前账号与环境", async () => {
  const s = setup(), p = s.rights
  await p.onShow()
  await p.withdrawConsentConfirmed()
  s.confirm = false
  await p.clearLocalFitness()
  assert.equal(s.storage.size, 4)
  s.confirm = true
  await p.clearLocalFitness()
  assert.deepEqual([...s.storage.keys()], [other, otherEnv, "fitness:v1:42"])
  delete s.api.getRuntimeConfig
  await p.clearLocalFitness()
  assert.deepEqual([...s.storage.keys()], [other, otherEnv])
})

test("身份不可用或清理失败时不误删、不报成功", async () => {
  const s = setup(), p = s.rights
  for (const response of [{ code: 40303 }, ok({ user: {} })]) {
    s.api.getMineProfile = async () => response
    await p.clearLocalFitness()
    assert.match(s.tips.at(-1), /失败/)
  }
  s.stack.unshift({ route: "pages/fitness/index", clearLocalFitness: () => false })
  await p.clearLocalFitness()
  assert.match(s.tips.at(-1), /失败/)
  assert.equal(p.data.isClearing, false)
  assert.equal(s.storage.size, 4)
})
