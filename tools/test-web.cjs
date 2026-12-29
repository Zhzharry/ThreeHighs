// Run from backend with node ../tools/test-web.cjs. No external packages or persistent database.
const {spawn} = require("node:child_process")
const {createServer} = require("node:http")
const {resolve} = require("node:path")
const {once} = require("node:events")
const root = resolve(__dirname, "..")
const backend = resolve(root, "backend")

const common = require("node:fs").readFileSync(resolve(root,"frontend/preview/common.js"),"utf8")
for (const [search, port] of [["",5000],["?apiPort=15000",15000],["?apiPort=evil.example",5000]]) {
  const base = require("node:vm").runInNewContext(common + "\nAPI_BASE_URL", {
    location:{search},URLSearchParams,document:{querySelectorAll:()=>[]}
  })
  require("node:assert/strict").equal(base,"http://127.0.0.1:"+port+"/api/v1")
}

const fixture = String.raw`
import sys, tempfile, subprocess, os, threading, logging, secrets
from pathlib import Path
from werkzeug.serving import make_server
from app import create_app
from app.config import Config

logging.getLogger("werkzeug").setLevel(logging.ERROR)
with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
    class TestConfig(Config):
        APP_ENV = "testing"
        SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        UPLOAD_FOLDER = tmp + "/uploads"
        SECRET_KEY = secrets.token_hex()
        AUTO_CREATE_TABLES = AUTH_REQUIRED = HEALTH_CONSENT_REQUIRED = TOKEN_VERSION_REQUIRED = True
        SEED_DEMO = PERSIST_DEMO_STATE = False
        DOMAIN_REPOSITORIES_ENABLED = True
        WECHAT_LOGIN_MODE = "mock"
        WECHAT_MOCK_OPENID = "web-test"
        ADMIN_USERNAME = "test"
        ADMIN_PASSWORD_HASH = ""
        ADMIN_PASSWORD = "test-only"
        RATELIMIT_STORAGE_URI = "memory://"
        CORS_ORIGINS = [sys.argv[1]]
    import app.services.coach as coach
    TestConfig.DEEPSEEK_API_KEY = "stub"
    coach.cloud = lambda *args: ("测试回答", "ok", 10)
    api = make_server("127.0.0.1", 0, create_app(TestConfig))
    threading.Thread(target=api.serve_forever, daemon=True).start()
    chrome = os.environ.get("CHROME_PATH") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    if not Path(chrome).exists():
        chrome = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
    width = int(os.environ.get("TEST_WIDTH", "1280"))
    browser = subprocess.Popen([chrome, "--headless=new",f"--window-size={width},940","--disable-background-networking","--disable-sync",
        "--disable-extensions","--no-first-run","--no-default-browser-check","--disable-gpu",
        "--user-data-dir="+tmp+"/browser",sys.argv[1]+"/?apiPort="+str(api.server_port)],
        stderr=subprocess.DEVNULL)
    try:
        sys.stdin.readline()
    finally:
        browser.terminate()
        browser.wait(timeout=8)
        api.shutdown()
`

async function exercise() {
  const find = selector => document.querySelector(selector)
  const assert = (condition, msg) => { if (!condition) throw Error(msg) }
  const wait = async (selector, check = () => true) => {
    for (let i=0; i<620; i++) {
      const el = find(selector)
      if (el && !find("main")?.inert && check(el)) return el
      await new Promise(r => setTimeout(r,50))
    }
    throw Error("等待 " + selector + " 超时 " + (find("#notice,.toast")?.textContent || ""))
  }
  const click = async selector => (await wait(selector)).click()
  const send = result => fetch("/result",{method:"POST",body:result})
  try {
    if (window!==window.top) assert(window.innerWidth===390,"内嵌视口宽度错误")
    assert(apiPort === Number(new URLSearchParams(location.search).get("apiPort")), "端口错误")
    if (location.pathname === "/admin.html") {
      find("[name=username]").value = "test"
      find("[name=password]").value = "test-only"
      await click(".login-card button")
      await wait("#users-body [data-action]")
      assert(find("#users-body").textContent.includes("138****0000"),"管理员列表未脱敏")
      await click("[data-view=users]")
      await click("[data-action=edit-user]")
      assert(!(await wait(".modal-fields [name=phone]")).value,"管理员编辑框泄露号码")
      await click(".modal-submit")
      await wait(".modal-backdrop",el => el.hidden)
      assert(find("#users-body").textContent.includes("138****0000"),"空值覆盖原号码")
      await click(".logout-button")
      await wait(".login-gate",el => !el.hidden)
      return send("PASS browser innerWidth="+window.innerWidth)
    }
    await click("#login button")
    await wait("#consent")
    assert(!find("#vitals") && !find(":checked"),"授权前访问或预选")
    document.querySelectorAll("#consent input").forEach(x => x.click())
    await click("#consent button")
    await wait("#vitals")
    await click("[data-act=review]")
    await wait("#reviewMetrics")
    find("#reviewMetrics [name=hip]").value="95"
    await click("#reviewMetrics button")
    await wait("#reviewMetrics [name=hip]",el=>el.defaultValue==="95")
    await click("[data-act=reviewDays][data-id='30']")
    await wait("[data-act=reviewDays][data-id='30']",el=>el.classList.contains("primary"))
    await click("[data-act=daily]")
    await wait("#vitals")
    find("[name=tasks]").value = "网页验证"
    await click("summary")
    await click("#template button")
    await click("[name=task]")
    await wait("[name=task]",el => el.checked)
    find("[name=systolic_pressure]").value = 125
    await click("#vitals button")
    await wait("#vitals",el => el.elements.systolic_pressure.defaultValue === "125")
    find("#meal [name=name]").value = "测试饮食"
    find("[name=amount]").value = "一份"
    await click("#meal button")
    await wait("[data-act=deleteMeal]")
    await click('nav [data-act="monitoring"]')
    const mon = await wait("#mon-entry")
    mon.elements.context.value="lab"
    mon.elements.tc.value="4.72"
    mon.elements.ldl.value="2.56"
    mon.elements.note.value="合成记录"
    // Simulate a lost GET after a successful POST without changing server behaviour.
    const realFetch = window.fetch
    let writes = 0, drop = true
    window.fetch = (url, opts) => {
      if (String(url).includes("/monitoring")) {
        if (opts?.method==="POST") writes++
        else if (drop && writes) { drop=false; return Promise.reject(Error("offline")) }
      }
      return realFetch(url, opts)
    }
    await click("#mon-entry button[type=submit]")
    await click("[data-act=mon-refresh]")
    assert(writes===1 && !drop, "刷新重复写入")
    window.fetch = realFetch
    await wait("#mon-list",el=>el.textContent.includes("4.72")&&el.textContent.includes("2.56"))
    await click("[data-act=mon-edit]")
    ;(await wait("#mon-entry [name=ldl]")).value="2.66"
    await click("#mon-entry button[type=submit]")
    await wait("#mon-list",el=>el.textContent.includes("2.66"))
    for(const [context,time,glucose] of [["before_exercise","08:30","5.9"],["after_exercise","09:45","5.6"]]) {
      const form=await wait("#mon-entry")
      form.elements.context.value=context
      form.elements.time.value=time
      form.elements.glucose.value=glucose
      await click("#mon-entry button[type=submit]")
      await wait("#mon-entry",el=>el!==form)
    }
    await wait("#mon-compare",el=>el.textContent.includes("-0.3"))
    assert(document.documentElement.scrollWidth<=window.innerWidth+1,"监测页横向溢出")
    await click("nav [data-act=fitness]")
    await click('[data-act="fit-tab"][data-id="body"]')
    const body=await wait("#fit-measurements")
    body.elements.weight_kg.value="80"
    body.elements.height_cm.value="180"
    await click("#fit-measurements button[type=submit]")
    await wait("#fit-measurements",el=>el.elements.weight_kg.defaultValue==="80")
    await click('[data-act="fit-tab"][data-id="train"]')
    await click('[data-act="fit-new"][data-id="general"]')
    ;(await wait(".fit-basics [name=duration_min]")).value="60"
    await click("[data-act=fit-add-exercise]")
    assert(find(".fit-exercise [name=name]").value==="高位下拉","动作库首项不正确")
    find(".fit-set [name=weight_kg]").value="40"
    find(".fit-set [name=reps]").value="8"
    for(let i=0;i<3;i++) await click("[data-act=fit-copy-set]")
    await click("[data-act=fit-all]")
    await wait("#fit-total",el=>el.textContent.replaceAll(",","").includes("2560"))
    assert(document.documentElement.scrollWidth<=window.innerWidth+1,"训练页横向溢出")
    await click("#fit-workout button[type=submit]")
    await wait(".fit-record",el=>el.textContent.includes("高位下拉"))
    await click('[data-act="fit-tab"][data-id="history"]')
    const query=await wait("#fit-history")
    query.elements.exercise.value="高位下拉"
    await click("#fit-history button[type=submit]")
    await wait(".fit-record",el=>el.textContent.replaceAll(",","").includes("2560"))
    assert(document.documentElement.scrollWidth<=window.innerWidth+1,"页面横向溢出")
    await click("nav [data-act=daily]")
    await wait("#vitals")
    const picker = find("#date")
    picker.stepDown()
    picker.dispatchEvent(new Event("change",{bubbles:true}))
    await wait("#date",el => el !== picker)
    assert(!find("#template"),"历史日期可修改模板")
    const yesterday = find("#date").value
    await click("[data-act=create-day]")
    await wait("#meal")
    assert(find("#date").value===yesterday, "补录日期发生漂移")
    await click("[data-act=trend]")
    await wait("#forecast",el => el.textContent.includes("暂无预测结果") && el.querySelector("p:not(.empty)")?.textContent)
    await click("[data-act=reports]")
    const sample = await fetch("/sample.pdf")
    const scan = new DataTransfer()
    scan.items.add(new File([await sample.blob()],"sample.pdf",{type:"application/pdf"}))
    ;(await wait("[name=file]")).files = scan.files
    await click("#upload button")
    await wait("#rows [name=value]",el => el.value==="7.32")
    assert(find("#rows [name=status]").value==="high","扫描件异常标志未正确显示")
    assert(find("#rows [name=reference_range]").value==="3.9-6.1","扫描件区间未回填")
    await click("[data-act=confirm]")
    await wait("#rows",el => el.disabled)
    await click("[data-act=reports]")
    const transfer = new DataTransfer()
    const blob = await new Promise(r => document.createElement("canvas").toBlob(r))
    transfer.items.add(new File([blob],"blank.png",{type:"image/png"}))
    ;(await wait("[name=file]")).files = transfer.files
    await click("#upload button")
    ;(await wait("[name=indicator_name]")).value = "测试指标"
    find("[name=value]").value = "1"
    find("[name=status]").value = "normal"
    find("[name=risk_level]").value = "low"
    await click("#indicators [type=submit]")
    await click("[data-act=confirm]")
    await wait("#rows",el => el.disabled)
    await click("[data-act=ai]")
    ;(await wait("[name=content]")).value = "测试"
    await click("#ask [type=submit]")
    await wait("#messages p:nth-child(2)")
    await click("[data-act=mine]")
    ;(await wait("[name=phone]")).value = "13800000000"
    await click("#profile button")
    await wait("#profile",el => el.textContent.includes("138****0000") && !el.elements.phone.value)
    window.confirm = () => true
    await click("[data-act=withdraw]")
    await wait("#consent")
    await click("[data-act=logout]")
    await wait("#login")
    find("[data-preview-link]").click()
  } catch (error) { await send(String(error) + "\n" + error.stack) }
}

async function test() {
  const web = spawn(process.execPath, [resolve(root,"frontend/preview/server.mjs")],
    {env:{...process.env,PORT:"0"},cwd:backend})
  let child, timeout
  let finish
  const outcome = new Promise(r => {finish = r})
  const runner = createServer(async (req,res) => {
    if (req.url.startsWith("/?") && process.env.TEST_WIDTH === "390") {
      // Chrome enforces a minimum outer window width. A nested viewport stays exactly 390 CSS pixels.
      const portNumber = Number(new URL(req.url, "http://localhost").searchParams.get("apiPort"))
      res.setHeader("Content-Type","text/html")
      res.end('<!doctype html><iframe width="390" height="844" src="/index.html?apiPort='+portNumber+'"></iframe>')
      return
    }
    if (req.url === "/sample.pdf") {
      res.setHeader("Content-Type","application/pdf")
      res.end(require("node:fs").readFileSync(resolve(root,"output/demo/v13/scanned.pdf")))
      return
    }
    if (req.url === "/result") {
      let body = ""
      for await (const chunk of req) body += chunk
      res.end()
      if (body.startsWith("PASS ")) console.log(body)
      finish(body.startsWith("PASS ") ? "PASS" : body)
      return
    }
    const response = await fetch("http://127.0.0.1:" + port + req.url)
    res.setHeader("Content-Type",response.headers.get("content-type"))
    let data = await response.text()
    if (response.headers.get("content-type").includes("text/html"))
      data += "<script>window.addEventListener('load',"+exercise.toString()+")</script>"
    res.end(data)
  })
  let port
  try {
    port = String((await once(web.stdout,"data"))[0]).match(/localhost:(\d+)/)[1]
    runner.listen(0,"127.0.0.1")
    await once(runner,"listening")
    child = spawn(resolve(root,".venv/Scripts/python.exe"),
      ["-B","-X","utf8","-c",fixture,"http://127.0.0.1:"+runner.address().port],
      {cwd:backend,stdio:["pipe","inherit","inherit"]})
    child.on("exit",code => finish("fixture exit "+code))
    timeout = setTimeout(() => finish("browser timeout"),125000)
    const result = await outcome
    if (result !== "PASS") throw Error(result)
    console.log("PASS 登录、授权、待办、体征、饮食、保存后断网重试不重写、血脂校正、运动前后血糖差额、体测、4组高位下拉2560kg及历史查询、空预测、扫描件识别与确认、空识别手录确认、AI、资料、撤回、退出、管理员登录与档案脱敏")
  } finally {
    clearTimeout(timeout)
    child?.stdin.end()
    runner.close()
    web.kill()
  }
}
test().catch(e => { console.error(e); process.exitCode = 1 })
