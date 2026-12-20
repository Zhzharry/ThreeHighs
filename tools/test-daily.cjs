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
async function run(){
  const month = calendarGrid("2028-02",{"2028-02-29":{has_record:true,has_alert:true}})
  assert.equal(month.length,42)
  assert.equal(month[0].date,"2028-01-31")
  assert.equal(month.filter(d=>!d.outside).length,29)
  assert.equal(month.find(d=>d.date==="2028-02-29").label,"提醒")
  assert.equal(calendarGrid("2027-01")[0].date,"2026-12-28")
  console.log("PASS leap day, Monday-first grid, calendar marks and New Year")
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
