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
  const review = fs.readFileSync(path.join(root,"frontend/preview/review.js"),"utf8")
  const ui = Function("document","sessionStorage","foodEditor","apiPort","API_BASE_URL","FormData",
    src.replace(/run\(resume\)\s*$/,"") + "\n"+review+"\nauthorized=true;return {save,api,forecastResults,retrievalInfo,report,showReview,renderChatMessage}")(
      document,sessionStorage,{dispose(){}},apiPort,"http://127.0.0.1:"+apiPort+"/api/v1",
      class extends FormData {constructor(form) {super();for(const [k,v] of Object.entries(form.fields))this.set(k,v)}})
  const old=ui.renderChatMessage({role:"assistant",content:"DeepSeek 解读 · 本次 54 Tokens · 仅供核对\n旧回答\n\n原始依据\n<详情>"})
  assert.doesNotMatch(old,/Tokens|<详情>/)
  assert.match(old,/旧回答.*查看依据.*&lt;详情&gt;/)
  const direct=ui.renderChatMessage({role:"assistant",mode:"deepseek",content:"模型正文",evidence:"<食物成分>"})
  assert.match(direct,/DeepSeek · AI 生成.*模型正文.*查看依据.*&lt;食物成分&gt;/)
  const none=ui.renderChatMessage({role:"assistant",mode:"deepseek",content:"聊天内容",evidence:""})
  assert.match(none,/DeepSeek · AI 生成.*聊天内容/)
  assert.doesNotMatch(none,/查看依据|Tokens/)
  await ui.save({id:"reviewMetrics",dataset:{day:date},fields:{hip:"96",weekly:"4"}})
  await ui.showReview(date,30)
  assert.match(el.innerHTML,/臀围 cm 96/)
  assert.match(el.innerHTML,/成长分析/)
  console.log("PASS Web 30 天成长分析和围度保存回读")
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
  const results=await ui.api("/predictions/vitals?days=1")
  assert.match(ui.forecastResults(results),/暂无预测结果/)
  const single=ui.forecastResults({predictions:[{date:"2027-01-01",fasting_glucose:6.7},{date:"2027-01-02",fasting_glucose:6.7}]})
  assert.match(single,/2027-01-01/)
  assert.doesNotMatch(single,/2027-01-02/)
  await assert.rejects(ui.save({id:"ask",dataset:{ready:"false"},fields:{content:"米饭热量"}}),/尚未配置/)
  await ui.save({id:"ask",dataset:{ready:"true"},fields:{content:"米饭热量"}})
  assert.match(el.innerHTML,/DeepSeek · AI 生成/)
  assert.doesNotMatch(el.innerHTML,/name="cloud"|仅本地|本地问答/)
  assert.match(el.innerHTML,/130/)
  console.log("PASS Web 页面函数 HTTP 联调，扫描 PDF 上传、回填、确认、删除、空预测和公开营养问答")
}
