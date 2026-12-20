// node tools/test-food-web.cjs — isolated preview tests, no browser, network or database.
const test = require("node:test")
const assert = require("node:assert/strict")
const {readFileSync} = require("node:fs")
const {join} = require("node:path")
const vm = require("node:vm")
const source = file => readFileSync(join(__dirname,"../frontend/preview",file),"utf8")
const app = source("app.js")
const tick = () => new Promise(resolve => setImmediate(resolve))
const fields = ["calories","carbs_g","protein_g","fiber_g","fat","sugar","salt"]
const values = {calories:174,carbs_g:38,protein_g:4,fiber_g:0.3,fat:0.5,sugar:0,salt:0.02}
const rice = {
  name:"米饭",amount:"一碗",food_id:"rice-1",...values,
  estimate:{status:"matched",method:"selected",label:"白米饭",grams:150,portion_note:"一碗约 150 g",
    source:"模拟库",filled:fields,missing:[],message:"仅供参考"}
}
const match = (overrides = {}) => ({food:{...rice,...overrides},candidates:[]})
const selection = {food_id:"rice-1",name:"白米饭",source:"模拟库",per100:{calories:116},portions:{碗:150}}

// Only the fieldset and event interfaces used by the editor. Parse actual input
// markup so name, value and checkbox regressions are visible in these tests.
function element() {
  return {dataset:{},addEventListener(type,fn) { this[type] = fn }}
}
function fieldset() {
  const status = element(), choices = element(), picked = element(), controls = {}
  return {
    ...element(),status,choices,picked,
    set innerHTML(html) {
      for (const [tag,name] of html.matchAll(/<input [^>]*?name="(\w+)"[^>]*>/g)) {
        const value = tag.match(/value="([^"]*)"/)?.[1] || ""
        controls[name] = {name,dataset:{},nextElementSibling:{},focus(){},
          checked:tag.includes(" checked"),value:value.replaceAll("&lt;","<").replaceAll("&gt;",">")}
      }
    },
    querySelector(selector) {
      if (selector === ".food-status") return status
      if (selector === ".food-picked") return picked
      if (selector === ".food-candidates") return choices
      return {}
    },
    elements:{namedItem:key => controls[key]},
    get: key => controls[key],
    type(key,value) {
      const target = controls[key]
      if (key === "manual_only") target.checked = value
      else target.value = String(value)
      this.input({target})
    },
    choose(id) {
      choices.click({target:{closest:() => ({dataset:{foodAction:id ? "select" : "retry",id}})}})
    }
  }
}

function setup(meals = []) {
  const section = element(), requests = [], timers = new Set(), rows = []
  const list = {
    children:rows,querySelectorAll:() => rows,
    append(row) {
      rows.push(row)
      row.isConnected = true
      row.remove = () => { row.isConnected = false; rows.splice(rows.indexOf(row),1) }
    },
    replaceChildren() { for (const row of [...rows]) row.remove() }
  }
  const form = {
    dataset:{id:"42"},elements:{meal_type:{}},scrollIntoView(){},
    closest:() => section,querySelectorAll:() => rows,
    querySelector:s => s === ".food-rows" ? list : {parentElement:{}}
  }
  const context = vm.createContext({
    document:{createElement:fieldset,querySelector(){},addEventListener(){}},
    AbortController,AbortSignal,FormData,apiPort:1234,API_BASE_URL:"https://mock.invalid/api/v1",
    sessionStorage:{getItem:() => "fake-token"},
    setTimeout(fn,ms) { assert.ok(ms > 0); timers.add(fn); return fn },
    clearTimeout:fn => timers.delete(fn),
    // Deliberately deliver late replies even after abort.
    fetch(url,options) {
      assert.equal(options.headers.Authorization,"Bearer fake-token")
      assert.equal(options.headers["Content-Type"],"application/json")
      const body = JSON.parse(options.body)
      return new Promise((resolve,reject) => {
        requests.push({url,method:options.method,body,signal:options.signal,reject,
          reply:data => resolve({ok:true,status:200,json:async () => ({code:0,data})})})
      })
    }
  })
  vm.runInContext(source("nutrition.js"),context)
  // Load the shared API and helpers without running the page's login bootstrap.
  vm.runInContext(app.slice(0,app.lastIndexOf("run(resume)")),context)
  const editor = vm.runInContext("foodEditor",context)
  const html = editor.section(42,meals)
  editor.mount(form,meals)
  return {
    rows,requests,form,html,
    flush() { for (const fn of [...timers]) { timers.delete(fn); fn() } },
    click(foodAction,id,row) {
      const button = {dataset:{foodAction,id},closest:() => row}
      section.click({target:{closest:() => button}})
    },
    async save() {
      const promise = editor.save(form)
      const req = requests.at(-1)
      req.reply({})
      await promise
      return req
    }
  }
}

test("旧表单直接赋值提交，首按钮、授权、接口和七项手填保持可用", async () => {
  const s = setup()
  assert.match(source("index.html"),/nutrition\.js[\s\S]*app\.js/)
  assert.match(s.html.split('<form id="meal"')[1].match(/<button[^>]*>/)[0],/type="submit"/)
  const [row] = s.rows
  row.get("name").value = " 测试饮食 "
  row.get("amount").value = "一份"
  for (const key of fields) row.get(key).value = String(values[key])
  const req = await s.save()
  assert.equal(req.url,"https://mock.invalid/api/v1/daily-records/42/meals")
  assert.equal(req.method,"POST")
  assert.deepEqual(req.body,{meal_type:"breakfast",foods:[{name:"测试饮食",amount:"一份",...values}]})
})

test("防抖、无默认份量、模糊候选、点选和改量重算，手填覆盖及换名清除", async () => {
  const s = setup(), [row] = s.rows
  row.type("name","白")
  row.type("name","白米")
  assert.equal(s.requests.length,0)
  s.flush()
  assert.equal(s.requests.length,1)
  const [a] = s.requests
  assert.equal(a.url,"https://mock.invalid/api/v1/nutrition/resolve")
  assert.equal(a.method,"POST")
  assert.deepEqual(a.body,{name:"白米",amount:""})
  a.reply(match())
  await tick()
  assert.equal(row.status.dataset.status,"need_amount")
  assert.equal(row.get("calories").value,"")
  row.type("amount","一碗")
  s.flush()
  s.requests[1].reply({food:{...rice,estimate:{...rice.estimate,method:"fuzzy"}},candidates:[selection]})
  await tick()
  assert.equal(row.status.dataset.status,"ambiguous")
  assert.match(row.choices.innerHTML,/data-food-action="select" data-id="rice-1">\s*白米饭/)
  assert.match(row.choices.innerHTML,/116 kcal.*150 g/)
  assert.equal(row.get("calories").value,"")
  row.choose("rice-1")
  assert.deepEqual(s.requests[2].body,{name:"白米",amount:"一碗",food_id:"rice-1"})
  s.requests[2].reply(match())
  await tick()
  assert.match(row.status.innerHTML,/白米饭.*150 g.*模拟库.*仅供参考/)
  for (const key of fields) assert.equal(row.get(key).dataset.auto,String(values[key]))
  row.type("sugar","0")
  row.type("protein_g","2.5")
  row.type("amount","两碗")
  assert.equal(row.get("calories").value,"")
  s.flush()
  const edited = {name:"白米",amount:"两碗",food_id:"rice-1",sugar:0,protein_g:2.5}
  assert.deepEqual(s.requests[3].body,edited)
  s.requests[3].reply(match({calories:348}))
  await tick()
  assert.equal(row.get("calories").value,"348")
  assert.equal(row.get("protein_g").value,"2.5")
  assert.deepEqual((await s.save()).body.foods,[edited])
  row.type("name","燕麦")
  assert.equal(row.get("calories").value,"")
  assert.equal(row.choices.innerHTML,"")
  s.flush()
  assert.deepEqual(s.requests.at(-1).body,{name:"燕麦",amount:"两碗",sugar:0,protein_g:2.5})
})

test("多行各自处理乱序、移除、失败重试、未知食物和完全手动", async () => {
  const s = setup()
  s.click("add")
  const [a,b] = s.rows
  a.type("name","米饭")
  a.type("amount","一碗")
  b.type("name","牛奶")
  b.type("amount","200 ml")
  s.flush()
  const [old,other] = s.requests
  a.type("amount","半碗")
  assert.ok(old.signal.aborted)
  assert.ok(!other.signal.aborted)
  s.flush()
  s.requests[2].reply(match({calories:87}))
  await tick()
  old.reply(match())
  other.reject(new Error("offline"))
  await tick()
  assert.equal(a.get("calories").value,"87")
  assert.equal(b.status.dataset.status,"error")
  b.choose()
  s.requests[3].reply(match({estimate:{status:"unknown",method:"none",filled:[],message:"暂无匹配"}}))
  await tick()
  assert.equal(b.status.dataset.status,"unknown")
  b.type("manual_only",true)
  b.type("fat",0)
  s.flush()
  assert.equal(s.requests.length,4)
  const manual = {name:"牛奶",amount:"200 ml",manual_only:true,fat:0}
  assert.deepEqual((await s.save()).body.foods,[{name:"米饭",amount:"半碗"},manual])
  a.type("name","米")
  s.flush()
  const late = s.requests.at(-1)
  s.click("remove","",a)
  assert.ok(late.signal.aborted)
  late.reply(match())
  await tick()
  assert.deepEqual((await s.save()).body.foods,[manual])
})

test("历史按字段区分待补、部分和零，编辑一餐保留其余食物与手动来源", async () => {
  const first = {...rice,salt:0,estimate:{...rice.estimate,filled:fields.filter(k => k !== "salt")}}
  delete first.fiber_g
  const second = {name:"<测试>",amount:"",sugar:0,estimate:{status:"manual",filled:[]}}
  const s = setup([{id:7,meal_type:"lunch",foods:[first,second]}])
  assert.match(s.html,/data-act="deleteMeal"/)
  assert.match(s.html,/&lt;测试&gt;/)
  assert.match(s.html,/174 kcal<\/dd>\s*<small>已知小计 · 含估算/)
  assert.match(s.html,/膳食纤维<\/dt>\s*<dd>待补/)
  assert.match(s.html,/总糖<\/dt>\s*<dd>0 g<\/dd>\s*<small>含估算/)
  s.click("edit","7")
  const [a,b] = s.rows
  assert.equal(a.get("calories").dataset.auto,"174")
  assert.equal(a.get("salt").dataset.auto,undefined)
  assert.ok(b.get("manual_only").checked)
  a.type("calories",0)
  const req = await s.save()
  assert.equal(req.method,"PUT")
  assert.equal(req.url,"https://mock.invalid/api/v1/meals/7")
  assert.deepEqual(req.body,{meal_type:"lunch",foods:[
    {name:"米饭",amount:"一碗",food_id:"rice-1",salt:0,calories:0},
    {name:"<测试>",amount:"",manual_only:true,sugar:0}
  ]})
  s.click("cancel")
  s.flush()
  assert.equal(s.form.dataset.mealId,"")
  assert.equal(s.rows.length,1)
  assert.equal(s.requests.length,1)
})

test("清空覆盖恢复估算，切换完全手动中止请求并清除选中 ID", async () => {
  const s = setup([{id:9,meal_type:"dinner",foods:[rice]}])
  s.click("edit","9")
  const [row] = s.rows
  row.type("fat",0)
  s.flush()
  const override = s.requests[0]
  assert.equal(override.body.fat,0)
  row.type("fat","")
  s.flush()
  const restore = s.requests[1]
  assert.ok(override.signal.aborted)
  assert.deepEqual(restore.body,{name:"米饭",amount:"一碗",food_id:"rice-1"})
  restore.reply(match())
  await tick()
  assert.equal(row.get("fat").dataset.auto,"0.5")
  row.type("salt",0)
  s.flush()
  const late = s.requests[2]
  row.type("manual_only",true)
  assert.ok(late.signal.aborted)
  late.reply(match())
  await tick()
  assert.equal(row.get("fat").value,"")
  assert.equal(row.status.dataset.status,"manual")
  assert.deepEqual((await s.save()).body.foods,[{name:"米饭",amount:"一碗",manual_only:true,salt:0}])
  row.type("manual_only",false)
  s.flush()
  assert.deepEqual(s.requests.at(-1).body,{name:"米饭",amount:"一碗",salt:0})
})
