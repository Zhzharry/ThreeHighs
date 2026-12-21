// Web page code over real HTTP, with a minimal DOM adapter (no browser required).
const fs = require("node:fs")
const path = require("node:path")
const assert = require("node:assert/strict")

module.exports = async function webFlow(apiPort, token, date) {
  assert.ok(token)
  const root = path.resolve(__dirname, "..")
  const el = {isConnected:true, classList:{toggle(){}}, querySelectorAll(){return []}}
  const document = {querySelector:()=>el,addEventListener(){}}
  const sessionStorage = {getItem:()=>token,removeItem(){}}
  const src = fs.readFileSync(path.join(root,"frontend/preview/app.js"),"utf8")
  const ui = Function("document","sessionStorage","foodEditor","apiPort","API_BASE_URL","FormData",
    src.replace(/run\(resume\)\s*$/,"") + "\nauthorized=true;return {save,api,forecastResults,retrievalInfo,report}")(
      document,sessionStorage,{dispose(){}},apiPort,"http://127.0.0.1:"+apiPort+"/api/v1",
      class extends FormData {constructor(form) {super();for(const [k,v] of Object.entries(form.fields))this.set(k,v)}})
  const file=new File([fs.readFileSync(path.join(root,"output/demo/v13/scanned.pdf"))],"scan.pdf",{type:"application/pdf"})
  await ui.save({id:"upload",dataset:{},fields:{file,report_date:date}})
  assert.match(el.innerHTML,/7\.32/)
  assert.match(el.innerHTML,/扫描 OCR/)
  assert.match(el.innerHTML,/3\.9-6\.1/)
  const {items:[report]}=await ui.api("/reports/history")
  await ui.api("/reports/"+report.id,"PATCH",{action:"confirm"})
  await ui.report(report.id)
  assert.match(el.innerHTML,/id="rows" disabled/)
  await ui.api("/reports/"+report.id,"DELETE")
  const results=await ui.api("/predictions/vitals?days=3")
  assert.match(ui.forecastResults(results),/暂无预测结果/)
  await ui.save({id:"ask",dataset:{},fields:{content:"米饭热量"}})
  assert.match(el.innerHTML,/local_ranked/)
  assert.match(el.innerHTML,/130/)
  console.log("PASS Web 页面函数 HTTP 联调，扫描 PDF 上传、回填、确认、删除、空预测和公开营养问答")
}
