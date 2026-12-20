const Connection = require("miniprogram-automator/out/Connection").default
const MiniProgram = require("miniprogram-automator/out/MiniProgram").default

const endpoint = process.env.MINIPROGRAM_AUTOMATION_ENDPOINT || "ws://127.0.0.1:9420"

function assert(condition, message) {
  if (!condition) throw new Error(message)
}

async function inspectTab(miniProgram, route, selector, expectedText) {
  await miniProgram.switchTab(`/${route}`)
  const page = await miniProgram.currentPage()
  await page.waitFor(800)
  const element = await page.$(selector)
  assert(page.path === route, `页面路径错误：期望 ${route}，实际 ${page.path}`)
  assert(element, `${route} 缺少关键元素 ${selector}`)
  const text = expectedText ? await element.text() : ""
  if (expectedText) assert(text.includes(expectedText), `${route} 关键文案不正确：${text}`)
  return { route, selector, text }
}

async function run() {
  // 新版微信开发者工具未在旧自动化协议中返回 SDKVersion，官方 SDK 的
  // connect() 会在兼容性检查阶段报错；直接复用其连接与页面协议即可继续验收。
  const connection = await Connection.create(endpoint)
  const miniProgram = new MiniProgram(connection)
  try {
    const results = []
    const current = await miniProgram.currentPage()
    if (current.path === "pages/consent/index") {
      throw Error("请在测试环境阅读并选择授权后重试，脚本不会自动代为同意。")
    }
    for (const name of ["daily", "fitness", "ai", "mine"]) {
      results.push(await inspectTab(miniProgram, "pages/"+name+"/index", name === "fitness" ? ".fitness" : "."+name+"-page"))
    }
    console.log("PASS 已连接模拟器的四个标签页", results.map(x=>x.route))
  } finally {
    await miniProgram.disconnect()
  }
}

run().catch((error) => {
  console.error(`小程序冒烟测试失败：${error.stack || error.message}`)
  process.exit(1)
})
