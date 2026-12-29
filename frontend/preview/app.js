const $ = selector => document.querySelector(selector)
const main = $("main")
const nav = $("nav")
const key = "access_token:" + apiPort
const today = () => new Intl.DateTimeFormat("sv-SE", {timeZone:"Asia/Shanghai"}).format(new Date())
const esc = value => String(value ?? "").replaceAll("&","&amp;").replaceAll("<","&lt;")
  .replaceAll(">","&gt;").replaceAll('"',"&quot;").replaceAll("'","&#39;")
const btn = (act, label, id = "", cls = "") =>
  `<button type="button" class="${cls}" data-act="${act}" data-id="${esc(id)}">${esc(label)}</button>`
const input = (name, label, value, attrs = "") =>
  `<label>${label}<input name="${name}" value="${esc(value)}" ${attrs}></label>`
const check = (name, label, checked = false, attrs = "") =>
  `<label class="check"><input type="checkbox" name="${name}" ${checked ? "checked" : ""} ${attrs}>${esc(label)}</label>`
const options = (choices, value) => Object.entries(choices).map(([k,v]) =>
  `<option value="${k}" ${k === value ? "selected" : ""}>${v}</option>`).join("")
const submit = label => `<button class="primary" type="submit">${label}</button>`
const empty = text => `<p class="empty">${esc(text)}</p>`
let token = sessionStorage.getItem(key)
let authorized = false
let busy = false
let chatSession = { personal:false, ids:[] }

function notice(message = "", error = false) {
  const el = $("#notice")
  el.hidden = !message
  el.textContent = message
  el.classList.toggle("error", error)
}

function view(tab, title, body) {
  foodEditor.dispose(main)
  nav.hidden = !authorized
  nav.querySelectorAll("button").forEach(b => b.classList.toggle("active", b.dataset.act === tab))
  main.innerHTML = `<h1>${esc(title)}</h1>${body}`
}

function login() {
  token = null
  authorized = false
  chatSession = {personal:false, ids:[]}
  sessionStorage.removeItem(key)
  view("", "三高健康管理", `<section class="gate"><h2>登录 Web 预览</h2>
    <p>本地预览使用后端配置的模拟微信账号，可能与其他测试人员共用。请仅使用测试数据。</p>
    <form id="login">${input("code","微信临时登录凭证（本地模拟模式可留空）","","maxlength=128 autocomplete=off")}
    ${submit("登录并检查授权")}</form></section>`)
}

async function api(path, method = "GET", data, signal) {
  const headers = token ? { Authorization: "Bearer " + token } : {}
  if (data !== undefined && !(data instanceof FormData)) {
    headers["Content-Type"] = "application/json"
    data = JSON.stringify(data)
  }
  const timeout = AbortSignal.timeout(path.endsWith("/recognize") ? 240000 : 120000)
  let response
  try {
    response = await fetch(API_BASE_URL + path, {method, headers, body:data, signal:signal ? AbortSignal.any([signal,timeout]) : timeout})
  } catch (error) {
    if (method !== "GET" && !signal?.aborted) error.unconfirmed = true
    throw error
  }
  const result = await response.json().catch(() => null) ?? {}
  signal?.throwIfAborted()
  if (response.status === 401 || Math.floor(result.code / 100) === 401 || result.code === 40302) login()
  if (result.code === 40303) {
    authorized = false
    chatSession = {personal:false, ids:[]}
    view("", "请重新授权", btn("resume","查看当前协议") + btn("logout","退出登录"))
  }
  if (!response.ok || result.code !== 0) {
    throw Object.assign(new Error(result.message || "请求失败，请重试"), {
      code:result.code, unconfirmed:result.code == null || response.status >= 500
    })
  }
  return result.data
}

async function resume() {
  if (!token) return login()
  authorized = false
  chatSession = {personal:false, ids:[]}
  view("", "检查授权", btn("resume","重新检查") + btn("logout","退出登录"))
  const consent = await api("/me/consents")
  if (consent?.required_complete === true) {
    authorized = true
    view("daily","每日记录",btn("daily","重新加载"))
    return daily()
  }
  const v = consent?.versions || {}
  view("", "隐私与授权", `<section class="gate"><h2>使用健康功能前，请逐项确认</h2>
    <form id="consent">
    ${check("privacy_policy_accepted","同意隐私政策 " + (v.privacy_policy || ""),false,"required")}
    <small>后端将保存账号、个人资料与授权记录，用于身份验证和管理个人数据。</small>
    ${check("user_agreement_accepted","同意用户协议 " + (v.user_agreement || ""),false,"required")}
    <small>请只提交有权使用的资料。趋势、预测与 AI 答复仅供参考，不能替代诊疗。</small>
    ${check("health_data_consent","授权处理血压、血糖、血脂、体测、运动、减重与饮食等健康数据，用于统计趋势和估算能耗 " + (v.health_data_consent || ""),false,"required")}
    <small>用于保存体征和饮食、分析趋势、识别和复核报告及健康问答。可在“我的”撤回授权。</small>
    <div class="row">${submit("确认授权并进入")}${btn("logout","退出登录")}${btn("closeAccount","永久注销账号","","danger")}</div></form></section>`)
}

const metrics = [
  ["systolic_pressure","收缩压",60,260,1], ["diastolic_pressure","舒张压",30,160,1],
  ["fasting_glucose","空腹血糖",1,40,0.1], ["postprandial_glucose","餐后血糖",1,40,0.1]
]
const dateBar = date => `<div class="row date"><input id="date" aria-label="查看日期" type="date" value="${esc(date)}" max="${today()}">
  ${btn("daily","回到今天")}<small>${date === today() ? "今天" : "历史记录"}</small></div>`

function noteList(id,title,...lists) {
  const notes = [...new Set(lists.filter(Array.isArray).flat().filter(s => typeof s === "string" && s.trim()).map(s=>s.trim()))]
  return notes.length ? `<div id="${id}" class="algorithm-notes"><b>${title}</b><ul>${notes.map(s=>`<li>${esc(s)}</li>`).join("")}</ul></div>` : ""
}

async function daily(date = today(), requireRecord = false) {
  const overview = date<=today() ? await api("/daily-records/summary?date="+encodeURIComponent(date)).catch(()=>null) : null
  const timeline = overview?.events ? `<section><h2>当日能量 · kcal</h2>摄入 ${esc(overview.intake??"—")}　运动 ${esc(overview.active)}　差额 ${esc(overview.balance??"未确认")}
    ${overview.events.map(e=>`<p>${esc(e.time)}　${esc(e.title)} · ${esc(e.detail)}${e.report_id?btn("report","查看",e.report_id):""}</p>`).join("")}</section>`:""
  let data
  try {
    data = await api(date === today() ? "/daily-records/today" : "/daily-records?date=" + encodeURIComponent(date))
  } catch (e) {
    if (requireRecord || e.code !== 40401) throw e
    return view("daily","每日记录",dateBar(date) + timeline + (overview?.alerts||[]).map(a=>`<aside>${esc(a.description)}</aside>`).join("") + empty("所选日期暂无每日表单") + btn("create-day","补录当天饮食与体征",date) + btn("monitoring","查看当天测量",date))
  }
  const {record, tasks = [], vitals, alerts = []} = data
  const day = record.record_date
  const {meals = []} = await api(`/daily-records/${record.id}/meals`)
  const done = tasks.filter(t => t.is_done).length
  view("daily","每日记录",`${dateBar(day)}${timeline}
    ${overview?.notify ? "<aside>有未读健康提醒，请查看下方记录。</aside>" : ""}
    ${overview?.due && done<tasks.length ? "<aside>已到每日提醒时间，还有 "+(tasks.length-done)+" 项待办。</aside>" : ""}
    ${alerts.map(a => `<aside><b>${esc(a.title)}</b>　${esc(a.description)}</aside>`).join("")}
    <div class="row mon-entry"><span>按时段记录血压、血糖和血脂</span>${btn("monitoring","添加或查阅多次测量",day)}</div>
    <div class="grid">
      <section class="tasks">
        <div class="row"><h2>当日待办</h2><strong>${done} / ${tasks.length}</strong></div>
        <progress value="${done}" max="${tasks.length || 1}"></progress>
        ${tasks.map(t => check("task",t.task_name,t.is_done,`data-id="${t.id}" ${day === today() ? "" : "disabled"}`)).join("") || empty("暂无待办")}
        ${day === today() ? `<details><summary>编辑今日待办模板</summary>
          <form id="template" data-day="${day}"><label>每行一项，今天起生效
          <textarea name="tasks" rows="4" required>${esc(tasks.map(t => t.task_name).join("\n"))}</textarea></label>
          ${submit("保存模板")}</form></details>` : "<small>历史待办不支持修改模板</small>"}
      </section>
      <section><h2>血压与血糖</h2>
        <form id="vitals" data-id="${record.id}"><div class="fields">
        ${metrics.map(([k,label,min,max,step]) => input(k,label + (step === 1 ? " · mmHg" : " · mmol/L"),vitals?.demo_fields?.includes(k) ? "" : vitals?.[k],
            `type="number" min="${min}" max="${max}" step="${step}" placeholder="未记录"`)).join("")}</div>
        <small>请填写实测值，未测项目留空。</small>${submit("保存体征")}</form>
      </section>
      ${foodEditor.section(record.id,meals)}
    </div>`)
  const insights = noteList("nutrition-insights","当日营养建议",data.nutrition?.insights)
  if (insights) $("#meal-history").insertAdjacentHTML("beforebegin",insights)
  foodEditor.mount($("#meal"),meals)
}

function forecastResults(result) {
  const statuses = {ok:"可预测",stale:"测量时间过早",insufficient_data:"样本不足"}
  const cards = metrics.map(([key,label]) => {
    const info = result.metrics?.[key]
    if (!info) return ""
    const unit = key.endsWith("_pressure") ? "mmHg" : "mmol/L"
    const method = ({ewma:"指数加权均值", last:"最近一次实测",damped_trend:"阻尼趋势",weekday:"同星期均值"})[info.method] || info.method || (info.status === "ok" && result.model_name)
    const mae = info.validation_mae
    const error = Number.isFinite(mae) && mae >= 0 ? esc(mae)+" "+unit : "暂无"
    return `<article data-metric="${key}"><b>${label}</b> · ${esc(statuses[info.status] || info.status)}
      <small>有效样本 ${esc(info.sample_count ?? "—")}　最近测量 ${esc(info.last_date || "—")}</small>
      ${method ? `<div>预测方法　${esc(method)}</div>` : ""}
      <div>验证平均绝对误差　${error}</div></article>`
  }).join("")
  return `<p>${esc(result.explanation)}</p>${table(result.predictions?.slice(0, 1),"暂无预测结果")}
    ${cards ? `<div class="forecast-metrics">${cards}</div><small>误差来自历史验证，与预测值单位相同。预测仅供参考，不能替代测量。</small>` : ""}`
}

function table(rows, missing) {
  if (!rows?.length || !rows.some(r => metrics.some(([k]) => r[k] != null))) return empty(missing)
  return `<div class="scroll"><table><thead><tr><th>日期</th>${metrics.map(([,label]) => `<th>${label}</th>`).join("")}</tr></thead>
    <tbody>${rows.map(r => `<tr><td>${esc(r.date)}</td>${metrics.map(([k]) => `<td>${esc(r[k] ?? "—")}</td>`).join("")}</tr>`).join("")}</tbody></table></div>`
}

async function trend(range = "7d") {
  const history = await api("/trends/vitals?range=" + range)
  view("trend","趋势与预测",`<p>血压单位为 mmHg，血糖单位为 mmol/L。破折号表示缺少数据。</p>
    <section><div class="row"><h2>实测记录</h2>${[7,30,90].map(n => btn("range",n+" 天",n+"d",range === n+"d" ? "active" : "")).join("")}</div>
      ${table(history?.points,"这段时间暂无测量数据")}</section>
    <section id="forecast"><h2>明日预测</h2><div aria-live="polite">正在读取预测…</div></section>
    <section><h2>预测方法对比</h2><form id="compareNext"><label>指标<select name="field"><option value="fasting_glucose">空腹血糖</option><option value="postprandial_glucose">餐后血糖</option><option value="systolic_pressure">收缩压</option><option value="diastolic_pressure">舒张压</option></select></label>${submit("比较模型")}</form><p id="compareNote" aria-live="polite"></p></section>`)
  const prediction = await api("/predictions/vitals?days=1")
    .catch(error => {
      if ($("#forecast")) $("#forecast div").textContent = "预测读取失败，请重新选择时间范围。"
      throw error
    })
  $("#forecast div").innerHTML = forecastResults(prediction || {})
}

const states = {uploaded:"已上传",recognizing:"识别中",extracting:"提取中",failed:"识别失败",
  review_pending:"待复核",completed:"已完成",rejected:"已驳回",archived:"已归档"}
const reportStatus = s => esc(states[s] || s)
async function reports(page = 1,q="",date="") {
  const {items, total} = await api("/reports/history?page=" + page + "&page_size=10&q="+encodeURIComponent(q)+"&date="+encodeURIComponent(date))
  view("reports","体检报告",`<section><h2>上传报告</h2>
    <form id="upload"><div class="fields">${input("report_date","体检日期",today(),`type=date max="${today()}" required`)}
    <label>图片或 PDF<input type="file" name="file" required accept=".png,.jpg,.jpeg,.webp,.pdf"></label></div>
    <small>支持图片或非加密 PDF，最多 30 页。上传请求总大小不超过 10 MiB。多页扫描件识别可能需要几分钟。</small>
    ${submit("上传并识别")}</form></section>
    <section><h2>报告历史</h2><form id="searchReports" class="fields">${input("q","文件名",q)}${input("date","体检日",date,"type=date")}${submit("筛选")}</form>${items.map(r => `<div class="row line">
      <small>${esc(r.report_date)}</small><b>${esc(r.file_name)}</b><span>${reportStatus(r.status)}</span>
      ${btn("report","查看",r.id)}</div>`).join("") || empty("暂无报告")}
    <div class="row">${page > 1 ? btn("page","上一页",page-1) : ""}${total > page*10 ? btn("page","下一页",page+1) : ""}</div></section>`)
}

function reportEvidence(r) {
  const text = [r.source_text,r.raw_text,r.original_text,r.source_line,r.raw_line,r.ocr_text]
    .find(s => typeof s === "string" && s.trim())
  const source = [r.source,r.ocr_source,r.extraction_method].find(s => typeof s === "string" && s.trim())
  const page = r.source_page ?? r.page_number
  if (!text && !source && page == null) return ""
  return `<div class="report-evidence wide">
    ${source ? `<b>来源</b> ${esc(source)} ` : ""}${page != null ? "第 "+esc(page)+" 页" : ""}
    ${text ? `<div><b>识别原文</b> ${esc(text)}</div>` : ""}</div>`
}

function indicator(r = {}) {
  return `<fieldset class="fields">
    ${reportEvidence(r)}
    ${input("indicator_name","指标名称",r.indicator_name,"required maxlength=100")}
    ${input("value","结果",r.value,"required maxlength=50")}
    ${input("unit","单位",r.unit,"maxlength=30")}
    <label class="report-range">报告参考区间<input name="reference_range" maxlength="100" value="${esc(r.reference_range)}" placeholder="报告未注明可留空"></label>
    <label>结果标记<select required name="status">${options({"":"待核对",normal:"正常",high:"偏高",low:"偏低",abnormal:"异常"},r.status || r.result_status)}</select></label>
    <label>风险等级<select required name="risk_level">${options({"":"请选择",low:"低",medium:"中",high:"高"},r.risk_level)}</select></label>
    ${input("indicator_code","指标代码（可选）",r.indicator_code,"maxlength=50")}
    ${btn("remove","移除此项","","danger")}</fieldset>`
}

async function report(id,notes = []) {
  const r = await api("/reports/" + id)
  const rows = await api(`/reports/${id}/indicators`) || []
  const edit = ["uploaded","failed","review_pending","rejected"].includes(r.status)
  const pending = rows.some(item => !["normal","high","low","abnormal"].includes(item.status || item.result_status))
  view("reports","报告详情",`<section><div class="row"><h2>${esc(r.file_name)}</h2>${btn("reports","报告列表")}</div>
    <p>${esc(r.report_date)} · ${reportStatus(r.status)}　${esc(r.summary)}</p>
    ${reportEvidence(r)}
    ${noteList("extraction-notes","识别说明",r.extraction_notes,notes)}
    <div class="row">${["uploaded","failed"].includes(r.status) ? btn("recognize","重新识别",id) : ""}
    <small>已提取 ${rows.length} 项，请对照原件补录遗漏项。保存后按参考范围重新计算状态。</small>${btn("original","下载原件",id)}${btn("report","刷新",id)}${btn("deleteReport","删除报告",id,"danger")}</div></section>
    <section><h2>报告指标</h2>
      ${!rows.length ? empty(edit ? "暂无识别结果，请对照原报告手动录入。" : "暂无指标") : edit ? "<p>请对照原报告核对结果、单位和报告参考区间。未注明的区间请留空。修改后先保存再确认。</p>" : ""}
      ${pending && edit ? "<aside>仍有指标待核对，请按原报告选择结果标记后保存。</aside>" : ""}
      <form id="indicators" data-id="${esc(id)}"><fieldset id="rows" ${edit ? "" : "disabled"}>
        ${rows.map(indicator).join("") || (edit ? indicator() : "")}</fieldset>
        ${edit ? `<div class="row">${btn("add","＋ 添加指标")}${submit("保存指标")}</div>` : ""}
      </form>
      ${rows.length && !pending && r.status === "review_pending" ? btn("confirm","确认已保存的指标",id,"primary") : ""}
    </section>`)
  return r
}

async function recognize(id) {
  view("reports","报告识别",`<section><h2>正在读取体检报告</h2>
    <div id="report-progress" role="status"><progress aria-label="识别进度"></progress>多页扫描件可能需要几分钟，请勿重复上传。</div>
    ${btn("report","刷新报告详情",id)}${btn("reports","报告列表")}</section>`)
  const panel = $("#report-progress")
  const controller = new AbortController()
  const {signal} = controller
  let notes = [], timer
  async function poll() {
    try {
      const state = await api(`/reports/${id}/progress`,"GET",undefined,signal)
      if (signal.aborted || !panel.isConnected) return
      if (Array.isArray(state.extraction_notes)) notes = state.extraction_notes
      const pct = Number.isFinite(state.progress) ? Math.max(0,Math.min(100,state.progress)) : null
      panel.innerHTML = `<progress aria-label="识别进度" max="100" ${pct == null ? "" : 'value="'+pct+'"'}></progress>
        ${reportStatus(state.status)} ${pct == null ? "" : pct+"%"}　${esc(state.message)}
        ${noteList("extraction-notes","识别说明",notes)}`
    } catch {
      // A progress read must never restart or cancel the recognition request.
    }
    if (!signal.aborted && panel.isConnected) timer = setTimeout(poll,2500)
  }
  timer = setTimeout(poll,2000)
  let warning = ""
  try {
    let result = await api(`/reports/${id}/recognize?background=1`,"POST",{})
    const until=Date.now()+310000
    while(["recognizing","extracting"].includes(result.status)){
      if(Date.now()>until)throw Error("识别等待超时，请刷新报告")
      await new Promise(resolve=>setTimeout(resolve,950))
      result=await api(`/reports/${id}/progress`)
    }
    if (Array.isArray(result?.extraction_notes)) notes = notes.concat(result.extraction_notes)
    if (result?.status === "failed") warning = result.message || "未识别到结果，请手动录入"
  } catch (e) {
    if (!authorized) throw e
    warning = e.name === "TimeoutError" ? "识别等待超时，请刷新报告状态，无需重复上传。" : e.message
  } finally {
    clearTimeout(timer)
    controller.abort()
  }
  if (!authorized || !panel.isConnected) return
  const detail = await report(id,notes)
  if (["review_pending","completed"].includes(detail.status)) warning = ""
  notice(warning, !!warning)
}

function retrievalInfo(retrieval) {
  if (!retrieval?.mode) return ""
  const labels = {local_ranked:"本地资料",local_tools:"本地计算",deepseek:"DeepSeek 智能对话",local_fallback:"已使用本地回答"}
  return '<small data-mode="'+esc(retrieval.mode)+'">'+(labels[retrieval.mode] || "本地问答")+(retrieval.semantic?" · 语义检索":"")+'</small>'
}

function renderChatMessage(m) {
  if (m.role === "user") return '<p class="self"><b>我</b><br>'+esc(m.content)+'</p>'
  const cloud = m.mode === "deepseek" || /^DeepSeek 解读 · /.test(m.content)
  const [text,oldEvidence] = m.content.replace(/^(.*?)(?: · )?本次\s*\d+\s*Tokens?\b/i,"$1")
    .replace(/^DeepSeek 解读 · (仅供核对|仅公开资料|结合记录)\r?\n/,"").split("\n\n原始依据\n")
  const evidence = m.evidence || oldEvidence
  const source = evidence ? '<details><summary>查看依据</summary>'+esc(evidence)+'</details>' : ""
  return '<p><b>'+(cloud ? "DeepSeek · AI 生成" : "本地回答")+'</b><br>'+esc(text)+'</p>'+source
}

async function ai(id = "",retrieval) {
  const path = "/ai/conversations"
  const {items,deepseek_configured} = await api(path + "?page=1&page_size=50")
  const messages = id ? await api(`${path}/${id}/messages`) : []
  if (!retrieval || String(id) !== String(chatSession.id)) chatSession.ids = []
  view("ai","AI 健康问答",`<div class="grid">
    <section><div class="row"><h2>最近会话</h2>${btn("ai","新对话")}</div>
      ${items.map(c => btn("chat",c.title,c.id,String(c.id) === String(id) ? "active history" : "history")).join("") || empty("暂无会话")}</section>
    <section><h2>${id ? "继续对话" : "新对话"}</h2><small>回复仅供参考，不能替代医生诊断。</small>
    <div id="messages">${messages.map(renderChatMessage).join("") || empty("今天想了解什么？可以查血压、看训练记录，也可以聊聊近况。")}</div>
    ${retrievalInfo(retrieval ?? messages.at(-1)?.retrieval)}
    <form id="ask" data-id="${id}" data-ready="${deepseek_configured === true}"><textarea aria-label="问题" name="content" rows="3" required maxlength="2000" placeholder="输入你的问题"></textarea>
    <strong>DeepSeek 智能对话</strong>
    <small>${deepseek_configured ? "发送即同意将问题、检索结果和最近最多 3 轮已授权问答发给 DeepSeek。请勿输入身份信息。" : "DeepSeek 暂不可用，请检查后端配置后刷新。"}</small>
    ${check("context","结合个人记录",chatSession.personal)}
    <small>开启后，相关健康记录摘要也会发送给 DeepSeek。</small>
    <div class="row">${deepseek_configured ? submit("发送") : '<button type="button" disabled>暂不可用</button>'}${id ? btn("deleteChat","删除会话",id,"danger") : ""}</div></form></section></div>`)
  const fields = $("#ask").elements
  if (fields?.context) fields.context.onchange = () => {
    chatSession.ids = []
    chatSession.personal = fields.context.checked
  }
  $("#messages").scrollTop = $("#messages").scrollHeight
}

const diseases = {hypertension:"高血压",diabetes:"糖尿病",hyperlipidemia:"高血脂"}
async function mine() {
  const {user, health_profile:h} = await api("/me/profile")
  const s = await api("/me/settings")
  view("mine","我的资料",`<div class="grid"><div><section><h2>账号信息</h2>
    <form id="profile">${input("nickname","昵称",user.nickname,"required maxlength=30")}
    ${input("age","年龄",user.age,"type=number min=1 max=120")}
    ${input("phone","手机号 · " + maskPhone(user.phone_masked || user.phone),"",'type=tel pattern="1[3-9][0-9]{9}" autocomplete=off placeholder="留空不修改"')}
    ${submit("更新资料")}</form></section>
    <section><h2>提醒设置</h2><form id="settings">
      ${check("alert","异常提醒",s.alert_push_enabled)}${check("reminder","每日记录提醒",s.daily_record_reminder_enabled)}
      ${input("time","提醒时间",s.daily_record_reminder_time,"type=time required")}${submit("保存提醒")}</form></section></div>
    <div><section><h2>健康档案</h2><form id="health">
      <div class="fields">${input("height_cm","身高 · cm",h.height_cm,"type=number min=80 max=240 step=0.1")}
      ${input("weight_kg","体重 · kg",h.weight_kg,"type=number min=20 max=300 step=0.1")}</div>
      <label>性别<select name="gender">${options({"":"未填写",男:"男",女:"女",其他:"其他"},h.gender)}</select></label>
      <div class="row">${Object.entries(diseases).map(([k,v]) => check("chronic_types",v,h.chronic_types?.includes(k),`value="${k}"`)).join("")}</div>
      ${input("medical_history","既往病史",h.medical_history,"maxlength=1000")}
      ${input("medications","用药情况",h.medications ?? h.medication,"maxlength=1000")}
      ${submit("保存档案")}</form></section>
      <section><h2>授权与登录</h2><div class="row">${btn("withdraw","撤回健康数据授权","","danger")}${btn("logout","退出登录")}</div></section></div></div>`)
}

// Retire the submitted form before either GET. A refresh never replays a write.
async function changeMeal(date,write,deleteId) {
  const area = $("#nutrition")
  if (!area || area.dataset.outcome) return
  try {
    const saved = await write()
    area.dataset.mealId = deleteId ?? saved?.id ?? ""
    area.dataset.outcome = deleteId ? "已删除" : "已保存"
  } catch (error) {
    if (!error?.unconfirmed || !area.isConnected) throw error
    area.dataset.outcome = "结果未确认"
  }
  if (!area.isConnected) return
  foodEditor.dispose(area)
  const unknown = area.dataset.outcome === "结果未确认"
  const message = unknown ? "写入结果未确认，请刷新核对饮食记录，勿重复提交。" : area.dataset.outcome + "，正在刷新列表…"
  area.innerHTML = `<h2>饮食记录</h2><p role="status">${message}</p>${btn("refreshMeals","刷新饮食记录",date)}`
  if (unknown) return notice(message,true)
  return refreshMeals(date)
}

async function refreshMeals(date) {
  const area = $("#nutrition")
  const outcome = area.dataset.outcome
  try {
    await daily(date,true)
  } catch (error) {
    if (!area.isConnected) throw error
    const message = outcome + "，列表刷新失败。请重新刷新，勿重复提交。"
    area.querySelector('[role="status"]').textContent = message
    return notice(message,true)
  }
  notice(outcome === "结果未确认" ? "列表已刷新，请核对饮食记录后再操作。" : outcome)
}

async function save(form) {
  if (form.id === "meal" && !form.isConnected) return
  const fd = new FormData(form)
  const data = Object.fromEntries(fd)
  const {id,day} = form.dataset
  if (form.id === "login") {
    const result = await api("/auth/wechat-login","POST",{code:data.code.trim() || "browser-preview"})
    if (!result?.token) throw new Error("未获得登录凭证")
    token = result.token
    sessionStorage.setItem(key,token)
    return resume()
  }
  if (form.id === "consent") {
    const fields = ["privacy_policy_accepted","user_agreement_accepted","health_data_consent"]
    if (!fields.every(k => fd.has(k))) throw new Error("请逐项确认授权")
    await api("/me/consents","PUT",Object.fromEntries(fields.map(k => [k,true])))
    return resume()
  }
  if (!authorized) return resume()
  const date = $("#date")?.value
  if (["template","vitals"].includes(form.id) && !foodEditor.allowDiscard()) return
  if (form.id.startsWith("fit-")) return fitnessSubmit(form)
  if (form.id.startsWith("mon-")) return monitoringSubmit(form)
  switch (form.id) {
    case "vitals": {
      const values = Object.entries(data).filter(([,v]) => v !== "").map(([k,v]) => [k,Number(v)])
      if (!values.length) throw new Error("请填写至少一项体征")
      await api(`/daily-records/${id}/vitals`,"PATCH",Object.fromEntries(values))
      break
    }
    case "template": {
      if (day !== today() || date !== today()) throw new Error("只能修改今天的待办模板，请回到今天")
      const items = data.tasks.split("\n").map(t => t.trim()).filter(Boolean)
        .map((task_name,i) => ({task_name,sort_order:i+1}))
      if (!items.length) throw new Error("请至少保留一项待办")
      await api("/daily-task-templates/current","PUT",{effective_date:day,items})
      break
    }
    case "meal": return changeMeal(date,() => foodEditor.save(form))
    case "upload": {
      fd.set("duplicate","reject")
      if (!data.file?.size) throw new Error("请选择非空文件")
      fd.set("source",/\.pdf$/i.test(data.file.name) ? "pdf" : "album")
      const upload = await api("/reports/upload","POST",fd)
      return recognize(upload.report_id)
    }
    case "indicators": {
      const items = Array.from(form.querySelectorAll("#rows > fieldset"),row =>
        Object.fromEntries(Array.from(row.elements).filter(el => el.name).map(el => [el.name,el.value.trim()])))
      if (!items.length) throw new Error("请至少录入一项指标")
      await api(`/reports/${id}/indicators`,"PUT",{items})
      await report(id)
      return notice("指标已保存，请核对后确认")
    }
    case "reviewMetrics": await api("/fitness/progress?date="+day,"PUT",data);return showReview(day,Number(form.dataset.days)||7)
    case "reviewPhoto": await api("/fitness/photo?date="+day,"POST",fd);return showReview(day,Number(form.dataset.days)||7)
    case "compareNext":{
      const result=await api("/predictions/compare?field="+encodeURIComponent(data.field))
      if(!form.isConnected)return
      const unit=data.field.endsWith("glucose")?"mmol/L":"mmHg"
      $("#compareNote").textContent=result.status==="ok" ?
        result.date+" 原趋势模型 "+result.baseline+"，XGBoost "+result.tree+" "+unit+
        "。最近六次平均绝对误差分别为 "+result.baseline_mae+" 和 "+result.tree_mae+
        "。优先参考"+result.preferred+"。"+(result.glucose?"血糖 RMSE "+result.glucose.rmse+"。":"")+
        "树模型起点 "+result.base+"，各项贡献 "+result.effects.map(x=>x.name+(x.missing?"（未记录）":"")+" "+x.delta).join("，")+"。仅供参考，不能说明病因。" :
        "已有 "+result.pairs+" 对。"+result.reason
      return
    }
    case "planMeal":{
      if(!foodEditor.allowDiscard())return
      const draft=await api("/nutrition/optimize","POST",{foods:fd.getAll("ingredient"),calories:+data.calories,protein_g:+data.protein_g,salt:+data.salt})
      if(form.isConnected)$("#meal").useDraft(draft)
      return
    }
    case "parseMeal":
    case "labelMeal":{
      if(!foodEditor.allowDiscard())return
      const label=form.id==="labelMeal"
      const draft=await api(label?"/nutrition/label":"/nutrition/parse","POST",label?fd:data)
      return $("#meal").useDraft(label?{foods:[draft.food],meal_type:"extra"}:draft)
    }
    case "searchReports":return reports(1,data.q,data.date)
    case "ask": {
      if (form.dataset.ready === "false") throw new Error("DeepSeek 尚未配置，请联系管理员")
      const content = data.content.trim()
      if (!content) throw new Error("请输入问题")
      const path = "/ai/conversations"
      const related_date = today()
      if (!id) form.dataset.id = (await api(path,"POST",{title:content.slice(0,50),source:"manual",related_date})).conversation_id
      const personal = fd.has("context")
      const ids = personal === chatSession.personal && String(chatSession.id) === String(form.dataset.id)
        ? chatSession.ids : []
      const reply = await api(`${path}/${form.dataset.id}/messages`,"POST",{
        content,related_date,use_daily_context:personal,retrieval_mode:"relevant",cloud_consent:true,context_ids:ids
      })
      if (reply.provider_status !== "ok" || reply.retrieval?.mode !== "deepseek" || !reply.assistant_message?.content?.trim())
        throw new Error("未收到 DeepSeek 回复，请重新发送。")
      chatSession = {id:form.dataset.id, personal, ids:ids.concat(reply.assistant_message.id).slice(-3)}
      if(reply.draft && confirm("转到今日餐食编辑器核对？")){
        await daily()
        return $("#meal").useDraft(reply.draft)
      }
      return ai(form.dataset.id,reply?.retrieval)
    }
    case "profile":
      if (!data.phone) delete data.phone
      if (!data.age) delete data.age
      else data.age = Number(data.age)
      await api("/me/profile","PUT",data)
      break
    case "health":
      data.chronic_types = fd.getAll("chronic_types")
      for (const k of ["height_cm","weight_kg"]) data[k] = data[k] ? Number(data[k]) : null
      await api("/me/health-profile","PUT",data)
      break
    case "settings":
      await api("/me/settings","PUT",{alert_push_enabled:fd.has("alert"),daily_record_reminder_enabled:fd.has("reminder"),daily_record_reminder_time:data.time})
      break
    default: return
  }
  if (date) await daily(date)
  else await mine()
  notice("已保存")
}

async function action(button) {
  const {act,id} = button.dataset
  if (act === "logout") {
    try { await api("/auth/logout","POST",{}) } finally { login() }
    return
  }
  if (act === "resume" || !authorized) return resume()
  if (["daily","review","fitness","monitoring","trend","mine","reports","ai","deleteMeal"].includes(act) &&
      !foodEditor.allowDiscard()) return
  if (act === "fitness") return fitness()
  if (act.startsWith("fit-")) return fitnessAction(act,id,button)
  if (act === "monitoring") return monitoring(id || $("#date")?.value || today())
  if (act.startsWith("mon-")) return monitoringAction(act,id,button)
  switch (act) {
    case "review": return showReview($("#date")?.value||today())
    case "reviewDays": return showReview($("#reviewDay").value,Number(id))
    case "favorite": {
      const name=prompt("收藏为菜谱或套餐，请填写名称")
      if(name?.trim()){await api("/nutrition/templates","POST",{meal_id:Number(id),name});notice("已收藏")}
      return
    }
    case "recipes": return showRecipes()
    case "dropRecipe":
      if(confirm("移除这项收藏？"))await api("/nutrition/templates?id="+id,"DELETE")
      return showRecipes()
    case "photoView":{
      const r=await fetch(API_BASE_URL+"/fitness/photo?date="+id,{headers:{Authorization:"Bearer "+token}})
      if(!r.ok)throw Error("照片读取失败")
      const url=URL.createObjectURL(await r.blob())
      $("#photoView").src=url
      setTimeout(()=>URL.revokeObjectURL(url),30000)
      return
    }
    case "photoDelete":
      if(confirm("删除这张照片？"))await api("/fitness/photo?date="+id,"DELETE")
      return showReview($("#reviewDay").value,Number($("#reviewDay").dataset.days)||7)
    case "daily": return daily(id || today())
    case "refreshMeals": return refreshMeals(id)
    case "create-day":
      try { await api("/daily-records","POST",{date:id}) }
      catch(e) { if (e.code !== 40901) throw e }
      return daily(id)
    case "trend": return trend()
    case "range": return trend(id)
    case "mine": return mine()
    case "reports": return reports()
    case "page": return reports(Number(id),$("#searchReports").elements.q.value,$("#searchReports").elements.date.value)
    case "original": {
      const response=await fetch(API_BASE_URL+"/reports/"+id+"/original",{headers:{Authorization:"Bearer "+token}})
      if (!response.ok) throw new Error("原件读取失败")
      const url=URL.createObjectURL(await response.blob())
      const a=document.createElement("a")
      a.href=url
      a.download="report."+(response.headers.get("Content-Type").includes("pdf")?"pdf":"image")
      a.click()
      setTimeout(()=>URL.revokeObjectURL(url),60000)
      return
    }
    case "report": return report(id)
    case "recognize": return recognize(id)
    case "add": $("#rows").insertAdjacentHTML("beforeend",indicator()); break
    case "remove": button.closest("fieldset").remove(); break
    case "confirm":
      await api("/reports/"+id,"PATCH",{action:"confirm"})
      return report(id)
    case "ai": case "chat": return ai(id)
    case "deleteChat":
      if (!confirm("删除此会话及全部消息？")) return
      await api("/ai/conversations/"+id,"DELETE")
      return ai()
    case "deleteReport":
      if (!confirm("永久删除报告和全部指标？")) return
      await api("/reports/"+id,"DELETE")
      return reports()
    case "deleteMeal":
      if (!confirm("删除这条饮食记录？")) return
      return changeMeal($("#date").value,() => api("/meals/"+id,"DELETE"),id)
    case "closeAccount":{
      if(prompt("将永久删除账号与个人健康数据，输入“永久注销”确认")!=="永久注销")return
      const r=await api("/me/account","DELETE",{confirmation:"永久注销"})
      login()
      return notice(r.pending_files?"已注销，部分文件待清理，请联系管理员":"已注销")
    }
    case "withdraw":
      if (!confirm("确认撤回授权？撤回后将暂停健康功能。")) return
      await api("/me/consents/withdraw","POST",{confirmation:"撤回授权"})
      return resume()
  }
  if (act === "add" || act === "remove") markDirty()
}

function markDirty() {
  const confirmButton = $('[data-act="confirm"]')
  if (confirmButton) confirmButton.disabled = true
}

async function run(fn) {
  if (busy) return
  busy = main.inert = nav.inert = true
  notice("正在处理…")
  try {
    await fn()
    if ($("#notice").textContent === "正在处理…") notice()
  } catch (e) {
    notice(e.message === "Failed to fetch" ? "连接失败，请检查本机 API 端口和跨域配置" : e.message,true)
  } finally {
    busy = main.inert = nav.inert = false
  }
}

document.addEventListener("change",({target}) => {
  if (target.form?.id==="mon-entry" && target.name==="date" && !target.form.dataset.id)
    target.form.elements.time.value=""
})

document.addEventListener("submit",event => {
  event.preventDefault()
  run(() => save(event.target))
})
document.addEventListener("click",event => {
  const button = event.target.closest("[data-act]")
  if (button) run(() => action(button))
})
document.addEventListener("input",event => {
  if (event.target.closest("#indicators")) markDirty()
})
document.addEventListener("change",({target}) => {
  if (target.id === "repTarget") {
    const day=$("#reviewDay")
    return run(()=>showReview(day.value,Number(day.dataset.days),Number(target.value)))
  }
  if (target.id === "reviewDay") {
    const selected=target.value
    target.value=target.defaultValue
    if (selected && selected <= today()) run(()=>showReview(selected,Number(target.dataset.days)||7))
  }
  if (target.id === "date") {
    const date = target.value
    target.value = target.defaultValue
    if (date && date <= today() && foodEditor.allowDiscard()) run(() => daily(date))
  }
  if (target.name === "task") run(async () => {
    try {
      await api("/daily-tasks/"+target.dataset.id,"PATCH",{is_done:target.checked})
    } catch (e) {
      target.checked = !target.checked
      throw e
    }
    const area = target.closest(".tasks")
    const boxes = Array.from(area.querySelectorAll('[name="task"]'))
    const done = boxes.filter(el => el.checked).length
    area.querySelector("strong").textContent = done + " / " + boxes.length
    area.querySelector("progress").value = done
  })
})
run(resume)
