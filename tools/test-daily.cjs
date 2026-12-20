const assert = require("node:assert/strict")
const fs = require("node:fs")
const source = fs.readFileSync(__dirname + "/../frontend/miniprogram/pages/daily/index.js","utf8")
const api = {}, messages = []
const {page,calendarGrid,chinaDay} = Function("require","wx","let page;const Page=p=>page=p;\n"+source+
  "\nreturn {page, calendarGrid,chinaDay}")(p=>p.endsWith("api")?api:{}, {showToast:o=>messages.push(o.title)})
page.setData = function (patch, cb) {
  for(const [key, value] of Object.entries(patch)){
    const parts = key.replace(/\[(\d+)\]/g, ".$1").split(".")
    const leaf = parts.pop()
    const parent = parts.reduce((p,k)=>p[k]??={},this.data)
    parent[leaf] = value
  }
  cb?.()
}
const event = d => ({currentTarget:{dataset:d}})
async function testNutrition() {
  const summary = { calories: 0, sugar: 0, fat: 0, salt: 0 }
  const load = async meals => {
    api.getMeals = async () => ({ code: 0, data: { meals, summary } })
    await page.loadMeals(41)
    return page.data.records.nutrition
  }
  const meal = (id, ...foods) => ({ id, foods, meal_name: "测试餐" })
  let finish
  api.getMeals = () => new Promise(resolve => { finish = resolve })
  page.applyDailyPayload({ record: { id: 41, record_date: "2024-03-04" }, nutrition: summary })
  assert.deepEqual(page.data.records.nutrition, [])
  finish({ code: 0, data: { meals: [meal(1, { name: "甲" })], summary } })
  await new Promise(setImmediate)
  const { records } = page.data
  assert.equal(records.meals[0].calories, "热量待补")
  assert.equal(records.meals[0].sugar, "待补")
  assert.equal(records.meals[0].salt, "待补")
  for (const rows of [records.nutrition, await load([])]) {
    assert.equal(rows.length, 4)
    assert.ok(rows.every(r => r.value === "待补" && !r.complete && r.progress === null && !r.progressStyle))
  }
  const zero = await load([meal(1, { name: "甲", calories: 0, sugar: "0", fat: 0, salt: 0 })])
  assert.deepEqual(zero.map(r => r.value), ["0 kcal", "0 g", "0 g", "0 g"])
  assert.ok(zero.every(r => r.complete && r.progress === 0))
  assert.equal(records.meals[0].sugar, "0 g")
  assert.equal(records.meals[0].salt, "0 g")
  const mixed = await load([
    meal(1, { name: "甲", calories: 400, sugar: 0, fat: 1.1 }, { name: "乙", sugar: null, fat: 2.2, salt: "" }),
    meal(2, { name: "丙", calories: 120, sugar: 3, fat: 6.7, salt: 0.5 })
  ])
  assert.deepEqual(mixed.map(r => r.value), ["已知小计 520 kcal", "已知小计 3 g", "10 g", "已知小计 0.5 g"])
  assert.deepEqual(mixed.map(r => r.progress), [null, null, 16, null])
  assert.equal(records.meals[0].calories, "已知小计 400 kcal")
  assert.equal(records.meals[0].sugar, "已知小计 0 g")
  assert.equal(records.meals[1].calories, "120 kcal")
  assert.equal(records.meals[0].otherFoods[0].name, "乙")
  const template = fs.readFileSync(__dirname + "/../frontend/miniprogram/pages/daily/index.wxml", "utf8")
  assert.match(template, /<view[^>]*wx:if="{{item.complete}}"[^>]*class="progress nutrition-progress"/)
  api.getMeals = async () => ({ code: 50001 })
  await page.loadMeals(41)
  assert.equal(page.data.mealStatus, "饮食读取失败")
  assert.deepEqual(records.nutrition, [])
  console.log("PASS meal and daily nutrients distinguish missing, explicit zero and partial totals across foods")
}

async function testCalendarResume() {
  const days = ["04", "05", "06"].map(day => ({ date: "2024-03-" + day, has_record: true }))
  let reads = 0, diaryReads = 0
  api.getDailyRecord = api.getTodayRecord = () => { diaryReads++; throw new Error("unexpected diary reload") }
  api.getCalendarMarks = async month => {
    assert.equal(month, "2024-03")
    return { code: 0, data: { days: days.slice(0, ++reads) } }
  }
  page.editDailyNote({ detail: { value: "未保存的备注" } })
  page.chooseMood({ detail: { value: 1 } })
  page.setData({ "vitalForm.weight_kg": "71", "mealForm.food_name": "未保存的餐食", taskDirty: true })
  try {
    await page.onShow()
    assert.equal(reads, 0)
    await page.loadCalendarMarks(page.data.selectedDate)
    for (const count of [2, 3]) {
      page.onHide()
      await page.onShow()
      assert.equal(reads, count)
      assert.equal(page.data.monthCalendar.find(d => d.date === days[count - 1].date).label, "已记")
      assert.deepEqual(page.data.monthSummary.map(s => s.value), [count + "天", count + "天", "0天"])
    }
    page.onHide()
    page.data.todayText = "2024-03-04"
    await page.onShow()
    assert.equal(page.data.todayText, chinaDay())
    assert.equal(page.data.selectedDate, "2024-03-04")
    assert.equal(page.data.currentRecordId, 41)
    assert.equal(diaryReads, 0)
    assert.deepEqual(page.data.noteForm, { mood: "愉快", note: "未保存的备注" })
    assert.equal(page.data.vitalForm.weight_kg, "71")
    assert.equal(page.data.mealForm.food_name, "未保存的餐食")
    assert.equal(page.data.taskDirty, true)
  } finally {
    page.onHide()
  }
  console.log("PASS calendar-only refresh on return, preserves selected day and diary drafts across midnight")
}

async function run(){
  const month = calendarGrid("2028-02",{"2028-02-29":{has_record:true,has_alert:true}})
  assert.equal(month.length,42)
  assert.equal(month[0].date,"2028-01-31")
  assert.equal(month.filter(d=>!d.outside).length,29)
  assert.equal(month.find(d=>d.date==="2028-02-29").label,"提醒")
  assert.equal(calendarGrid("2027-01")[0].date,"2026-12-28")
  console.log("PASS leap day, Monday-first grid, calendar marks and New Year")
  await testNutrition()
  await testCalendarResume()
  let resolveOld, latest
  api.getDailyRecord = () => new Promise(r=>resolveOld=r)
  api.getTodayRecord = async () => ({code:0,data:chinaDay()})
  page.applyDailyPayload = d=>latest=d
  page.loadCalendarMarks=()=>{}
  const stale = page.loadDailyRecord("2021-01-01")
  await page.loadDailyRecord(chinaDay())
  resolveOld({code:0,data:"stale"})
  await stale
  assert.equal(latest,chinaDay())
  const trend = r=>page.switchTrendRange(event({range:r}))
  api.getVitalsTrend = range => range==="30d"?new Promise(r=>resolveOld=r):Promise.resolve({code:0,data:{points:[]}})
  page.data.trendRange="7d"
  page.renderTrendChart=()=>{}
  trend("30d")
  trend("7d")
  resolveOld({code:0,data:{points:[{date:chinaDay(),systolic_pressure:135}]}})
  await new Promise(setImmediate)
  assert.equal(page.data.trendRange,"7d")
  assert.deepEqual(page.data.trendPoints,[])
  console.log("PASS stale record and stale trend responses ignored")
  page.data.selectedDate="2021-01-01"
  page.data.records.tasks=[{id:1,name:"test",done:false}]
  let calls=0
  api.updateDailyTask=async()=>{calls++;return {code:0}}
  await page.toggleTaskDone(event({index:0}))
  assert.equal(calls,0)
  page.data.selectedDate=chinaDay()
  page.data.taskDirty=false
  await page.toggleTaskDone(event({index:0}))
  assert.equal(calls,1)
  assert.equal(page.data.completionRate,100)
  page.addTaskItem()
  const item={...event({index:1}),detail:{value:"test2"}}
  page.editTaskName(item)
  api.updateTaskTemplate=async body=>{
    assert.equal(body.effective_date,chinaDay())
    assert.equal(body.items[1].task_name,"test2")
    return {code:0}
  }
  api.getDailyTasks=async()=>({code:0,data:[{id:1,task_name:"test",is_done:true},{id:2,task_name:"test2",is_done:false}]})
  await page.saveTaskTemplate()
  assert.equal(page.data.taskDirty,false)
  assert.equal(page.data.completionRate,50)
  console.log("PASS read-only history and task save with refreshed IDs")
  page.data.records.selectedReport={reportId:2}
  let id
  page.loadReportDetail=i=>id=i
  page.loadReportHistory=()=>{}
  api.startReportRecognize=async()=>({code:0,data:{status:"failed"}})
  await page.startRecognition()
  assert.equal(id,2)
  assert.equal(page.data.records.isRecognizing,false)
  assert.match(messages.at(-1),/手动录入/)
  console.log("PASS failed recognition offers manual correction")
}
run().catch(e=>{console.error(e);process.exitCode=1})
