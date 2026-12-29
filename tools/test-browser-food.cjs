// node tools/test-browser-food.cjs
// As in test-web.cjs, inject the exercise into the actual preview pages and
// run Chrome/Edge with a fresh profile and a real, isolated Flask application.
const {spawn} = require("node:child_process")
const {createServer} = require("node:http")
const {readFile} = require("node:fs/promises")
const {resolve,extname} = require("node:path")
const {once} = require("node:events")
const root = resolve(__dirname,"..")

const fixture = String.raw`
import logging, os, secrets, subprocess, sys, tempfile, threading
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
        WECHAT_MOCK_OPENID = "food-browser-test"
        ADMIN_USERNAME = "test"
        ADMIN_PASSWORD_HASH = ""
        ADMIN_PASSWORD = "test-only"
        RATELIMIT_STORAGE_URI = "memory://"
        CORS_ORIGINS = [sys.argv[1]]

    app = create_app(TestConfig)
    api = make_server("127.0.0.1", 0, app)
    threading.Thread(target=api.serve_forever, daemon=True).start()
    chrome = os.environ.get("CHROME_PATH") or r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    if not Path(chrome).is_file():
        chrome = r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"
    browser = subprocess.Popen([chrome, "--headless=new", "--window-size=1440,1100",
        "--disable-background-networking", "--disable-sync", "--disable-extensions",
        "--no-first-run", "--no-default-browser-check", "--disable-gpu",
        "--user-data-dir="+tmp+"/browser", sys.argv[1]+"/?apiPort="+str(api.server_port)],
        stderr=subprocess.DEVNULL)
    try:
        sys.stdin.readline()
    finally:
        browser.terminate()
        try:
            browser.wait(timeout=8)
        except subprocess.TimeoutExpired:
            browser.kill()
            browser.wait()
        api.shutdown()
`

async function exercise(width) {
  const find = selector => document.querySelector(selector)
  const all = selector => [...document.querySelectorAll(selector)]
  const assert = (ok,message) => { if (!ok) throw Error(message) }
  const near = (actual,expected,label) => assert(Number.isFinite(actual) &&
    Math.abs(actual-expected)<0.011,label+" 期望 "+expected+" 实际 "+actual)
  const send = result => fetch("/result",{method:"POST",body:result})
  let step = "初始化"
  const wait = async (selector,check = () => true) => {
    for (let i=0;i<200;i++) {
      const el = find(selector)
      if (el && !find("main")?.inert && check(el)) return el
      const error = find("#notice.error:not([hidden]),.toast.error:not([hidden])")
      if (error) throw Error(error.textContent)
      if (find('.food-status[data-status="error"]')) throw Error("食物解析请求失败")
      await new Promise(r => setTimeout(r,50))
    }
    throw Error("超时 "+selector+" "+(find("#notice,.toast")?.textContent || "")+
      " "+all(".food-status").map(el=>el.textContent).join(" / "))
  }
  const click = async selector => {
    const el = await wait(selector,x => !x.disabled && x.getClientRects().length)
    el.scrollIntoView({block:"center",inline:"center"})
    el.click()
  }
  const fill = (selector,value) => {
    const el = find(selector)
    assert(el && !el.disabled && el.getClientRects().length,"无法输入 "+selector)
    el.value = String(value)
    el.dispatchEvent(new Event("input",{bubbles:true}))
    el.dispatchEvent(new Event("change",{bubbles:true}))
  }
  const layout = () => assert(document.documentElement.scrollWidth<=width+1,
    "用户页面横向溢出 "+document.documentElement.scrollWidth+"px")
  const custom = "联调燕麦脆方"
  const nutrients = {calories:320,carbs_g:48,protein_g:12,fiber_g:8,fat:9,sugar:0,salt:0.42}
  const row = n => "#meal .food-row:nth-child("+n+") "
  const field = (n,key) => row(n)+"[name="+key+"]"
  const put = (n,key,value) => fill(field(n,key),value)
  const auto = async (n,key="calories") => {
    await wait(row(n)+'.food-status[data-status="matched"]')
    const el = await wait(field(n,key)+"[data-auto]",x => x.value!=="")
    return el.valueAsNumber
  }
  const energy = async expected => {
    await click("nav [data-act=fitness]")
    await click('[data-act="fit-tab"][data-id="body"]')
    const card = await wait("#fit-energy-card")
    const intake = card.querySelector(".fit-stats > div:first-child")
    assert(intake.querySelector("small").textContent==="饮食摄入","未找到摄入统计")
    const text = intake.querySelector("b").textContent.trim().replaceAll(",","")
    if (expected == null) {
      assert(text==="—" && card.querySelector("[name=complete]").disabled,"删除后仍显示完整摄入 "+text)
    } else {
      near(parseFloat(text),expected,"能量页摄入")
      assert(!card.querySelector("[name=complete]").disabled,"完整热量被误判为缺失")
    }
    layout()
    await click("#fit-energy-card [data-act=daily]")
    await wait("#meal")
  }
  try {
    assert(innerWidth===width,"视口宽度 "+innerWidth)
    assert(apiPort===Number(new URLSearchParams(location.search).get("apiPort")),"API 端口不符")
    if (location.pathname==="/admin.html") {
      step = "管理员登录与新增"
      await wait(".login-gate",el=>!el.hidden)
      fill(".login-card [name=username]","test")
      fill(".login-card [name=password]","test-only")
      await click(".login-card button")
      await wait(".connection-dot.online")
      await click("[data-view=foods]")
      await click("[data-action=new-food]")
      await wait(".modal-backdrop",el=>!el.hidden)
      for (const [key,value] of Object.entries({name:custom,category:"测试",unit:"100g",...nutrients})) {
        fill(".modal-fields [name="+key+"]",value)
      }
      await click(".modal-submit")
      await wait(".modal-backdrop",el=>el.hidden)
      fill("#food-keyword",custom)
      const previousRow = find("#foods-body tr")
      await click("[data-action=search-foods]")
      await wait("#foods-body tr",el=>el!==previousRow)
      const saved = await wait("#foods-body tr",el=>el.querySelector("strong")?.textContent===custom)
      assert(saved.cells[2].textContent.includes("100g"),"自定义单位未保存")
      Object.values(nutrients).forEach((v,i)=>near(parseFloat(saved.cells[i+3].textContent),v,"管理员列表第 "+(i+1)+" 项"))
      assert(document.documentElement.scrollWidth<=width,"管理页溢出")
      sessionStorage.setItem("adminWidth",String(document.documentElement.scrollWidth))
      await click(".logout-button")
      await wait(".login-gate",el=>!el.hidden)
      await click(".login-card [data-preview-link]")
      return
    }

    const adminWidth = sessionStorage.getItem("adminWidth")
    assert(adminWidth,"未完成后台新增流程")
    step = "用户登录与授权"
    await click("#login button")
    await wait("#consent")
    all("#consent input").forEach(el=>el.click())
    await click("#consent button")
    await wait("#meal")
    assert(!find(".meal-history"),"隔离账号存在旧记录")
    // Inject one read failure after each successful write to verify recovery never resubmits.
    let failRead = null
    const requests = []
    const realFetch = window.fetch.bind(window)
    window.fetch = (url,options) => {
      const path = new URL(url,location.href).pathname
      if (/\/(nutrition\/resolve|meals(?:\/\d+)?)$/.test(path) && options?.method!=="GET") {
        requests.push({path,method:options.method,body:options.body && JSON.parse(options.body)})
      }
      if (failRead && (!options?.method || options.method==="GET") && failRead.test(path)) {
        failRead = null
        return Promise.reject(new TypeError("offline"))
      }
      return realFetch(url,options)
    }
    step = "米饭 100g、改量和手填零"
    put(1,"name","米饭")
    await wait(row(1)+'[data-status="need_amount"]')
    assert(!find(row(1)+"[data-auto]"),"空份量自动填值")
    put(1,"amount","100g")
    const kcal = await auto(1)
    near(kcal,130,"米饭 100g")
    put(1,"amount","150g")
    near(await auto(1),195,"米饭 150g")
    assert(await auto(1,"protein_g")>0,"米饭蛋白质未估算")
    put(1,"protein_g",0)
    near(await auto(1),195,"手填后热量")
    const zero = () => assert(find(field(1,"protein_g")).value==="0" &&
      !find(field(1,"protein_g")).hasAttribute("data-auto"),"手填 0 未保留")
    zero()
    step = "米饭饭模糊确认"
    await click("[data-food-action=add]")
    put(2,"name","米饭饭")
    put(2,"amount","100g")
    await wait(row(2)+'[data-status="ambiguous"]')
    assert(!find(row(2)+"[data-auto]"),"未点选就已估算")
    const choice = row(2)+'[data-food-action=select]'
    const selected = (await wait(choice)).dataset.id
    layout()
    await click(choice)
    near(await auto(2),kcal,"点选后热量")
    assert(selected && requests.at(-1).body.food_id===selected,"点选未携带 ID")
    step = "自定义食物跨页面七项换算"
    await click("[data-food-action=add]")
    put(3,"name",custom)
    put(3,"amount","50g")
    for (const [key,value] of Object.entries(nutrients)) near(await auto(3,key),value/2,key)
    layout()

    const save = async (method,total) => {
      const old = find("#meal")
      failRead = method==="POST" ? /daily-records\/today$/ : /daily-records\/\d+\/meals$/
      await click("#meal button")
      await wait("#nutrition [role=status]", el=>el.textContent.includes("已保存，列表刷新失败"))
      assert(!find("#meal"),"列表刷新失败仍能重复提交")
      await click("[data-act=refreshMeals]")
      await wait("#meal",el=>el!==old)
      const write = requests.at(-1)
      assert(requests.filter(r=>r.method===method && r.path===write.path).length===1,"重复写入")
      const target = method==="POST" ? /\/daily-records\/\d+\/meals$/ : /\/meals\/\d+$/
      assert(write.method===method && target.test(write.path),"保存方法或路径错误")
      const foods = write.body.foods
      assert(foods.length===3 && foods[0].protein_g===0 && foods[1].food_id===selected,"多食物、零值或 ID 丢失")
      for (const [i,food] of foods.entries()) {
        const keys = Object.keys(food).filter(k=>!["name","amount","food_id"].includes(k))
        assert(keys.join(",")===(i===0?"protein_g":""),"回传自动字段 "+keys)
      }
      assert(all(".meal-history").length===1 && all(".meal-item").length===3,"历史食物条数错误")
      assert(all(".meal-item")[0].textContent.includes("蛋白质 0 g"),"历史未显示手填零")
      assert(find("#meal-history").textContent.includes(custom) && find("#meal-history").textContent.includes("估算"),"缺少食物或估算标识")
      assert(all(".food-summary [data-key]").length===7,"汇总缺项")
      near(parseFloat(find(".food-summary [data-key=calories] dd").textContent),total,"历史热量")
      layout()
      await energy(total)
    }
    step = "切日拒绝放弃、待办刷新不丢草稿"
    const initialDate = find("#date").value
    const initialForm = find("#meal")
    let prompted = false
    window.confirm = message => { prompted = message.includes("餐食尚未保存"); return false }
    fill("#date","2020-01-02")
    assert(prompted && find("#date").value===initialDate,"切日未保留草稿")
    if (find('[name=task]')) {
      await click('[name=task]')
      await wait("#meal")
      assert(find("#meal")===initialForm && find(field(3,"name")).value===custom,"勾选待办丢失草稿")
    }
    step = "保存三项并查询能量"
    const before = 195+130+160
    await save("POST",before)
    step = "编辑已有多食物并核对能量变化"
    await click("[data-food-action=edit]")
    assert(all("#meal .food-row").length===3 && find(field(3,"name")).value===custom,"编辑未回填")
    zero()
    near(await auto(1),195,"编辑回填")
    put(2,"amount","150g")
    near(await auto(2),195,"已选食物改量")
    zero()
    const after = 195+195+160
    await save("PUT",after)
    step = "删除整餐并复查能量"
    const previous = find("#meal")
    window.confirm = message => message.includes("删除这条饮食记录")
    await click("[data-act=deleteMeal]")
    await wait("#meal",el=>el!==previous)
    assert(requests.at(-1).method==="DELETE" && !find(".meal-history"),"整餐删除失败")
    await energy(null)
    assert(!find(".meal-history"),"再次进入仍有饮食记录")
    step="配餐求解与草稿"
    find("#planMeal").closest("details").open=true
    for(const opt of all("#planMeal option").slice(0,3)) opt.selected=true
    for(const [name,value] of Object.entries({calories:520,protein_g:30,salt:1}))
      fill("#planMeal [name="+name+"]",value)
    await click("#planMeal button")
    await wait(field(3,"name"),x=>!!x.value)
    assert(!find(".meal-history"),"草稿不应自动保存")
    layout()
    await send("PASS "+width+"px 配餐草稿、管理后台内容宽 "+adminWidth+"px，保存后两种刷新断网仅重读、自定义食物七项、米饭 "+kcal+
      " kcal/100g、改量、手填 0、模糊确认、多食物，能量 "+before+" → "+after+" → 缺失")
  } catch (error) {
    await send("FAIL "+width+"px "+step+" "+error.stack)
  }
}

async function run(width) {
  let finish, child, timeout
  const outcome = new Promise(r=>{finish=r})
  const mime = {".html":"text/html",".css":"text/css",".js":"application/javascript"}
  const server = createServer(async (req,res) => {
    try {
      const url = new URL(req.url,"http://127.0.0.1")
      if (url.pathname==="/result" && req.method==="POST") {
        let body = ""
        for await (const chunk of req) body+=chunk
        res.end()
        finish(body)
        return
      }
      if (url.pathname==="/") {
        // Chrome has a minimum outer width. Both documents navigate in the same frame.
        const port = Number(url.searchParams.get("apiPort"))
        res.writeHead(200,{"Content-Type":"text/html; charset=utf-8"})
        res.end(`<!doctype html><iframe width="${width}" height="${width===390?844:940}" src="/admin.html?apiPort=${port}"></iframe>`)
        return
      }
      if (!/^\/[\w.-]+\.(html|css|js)$/.test(url.pathname)) return res.writeHead(404).end()
      const type = extname(url.pathname)
      let data = await readFile(resolve(root,"frontend/preview",url.pathname.slice(1)),"utf8")
      if (type===".html") data += `<script>window.addEventListener('load',()=> (${exercise.toString()})(${width}))</script>`
      res.writeHead(200,{"Content-Type":mime[type]+"; charset=utf-8","Cache-Control":"no-store"})
      res.end(data)
    } catch (error) {
      res.writeHead(500).end()
      finish(String(error))
    }
  })
  try {
    server.listen(0,"127.0.0.1")
    await once(server,"listening")
    const origin = "http://127.0.0.1:"+server.address().port
    child = spawn(resolve(root,".venv/Scripts/python.exe"),["-B","-X","utf8","-c",fixture,origin],
      {cwd:resolve(root,"backend"),stdio:["pipe","inherit","inherit"]})
    child.on("error",error=>finish(String(error)))
    child.on("exit",code=>finish("fixture exit "+code))
    timeout = setTimeout(()=>finish("browser timeout"),65000)
    const result = await outcome
    if (!result.startsWith("PASS ")) throw Error(result)
    console.log(result)
  } finally {
    clearTimeout(timeout)
    server.close()
    if (child?.pid && child.exitCode===null) {
      const closed = once(child,"close")
      child.stdin.end()
      await closed
    }
  }
}

async function main() {
  for (const width of [390,1280]) {
    try { await run(width) }
    catch (error) { console.error(width,error.message); process.exitCode=1 }
  }
}
main().catch(error=>{console.error(error); process.exitCode=1})
