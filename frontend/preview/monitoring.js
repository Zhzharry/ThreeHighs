// Independent repeated readings; the daily form and confirmed lab reports remain read-only here.
const monitorUI = (() => {
  const contexts = {morning:"晨间",evening:"晚间",fasting:"空腹",postmeal:"餐后",premeal:"餐前",post1h:"餐后1小时",post2h:"餐后2小时",bedtime:"睡前",random:"随机",
    before_exercise:"运动前",after_exercise:"运动后",lab:"化验",other:"其他"}
  const labels = {systolic_pressure:"收缩压",diastolic_pressure:"舒张压",pulse:"脉搏",glucose:"血糖",
    tc:"总胆固醇 TC",tg:"甘油三酯 TG",ldl:"低密度脂蛋白 LDL-C",hdl:"高密度脂蛋白 HDL-C"}
  const names = {daily:"每日记录",manual:"手动记录",report:"已确认报告"}
  const unit = k => k.endsWith("_pressure") ? "mmHg" : k==="pulse" ? "次/分" : "mmol/L"
  const days = {1:"单日",7:"近 7 天",30:"近 30 天",90:"近 90 天"}
  let current, readings, page = 0
  const field = (key, label, opts, value) =>
    `<label>${label}<select name="${key}">${options(opts,value)}</select></label>`
  const values = (row) => Object.keys(labels).filter(k=>row[k]!=null)
    .map(k=>`<span><small>${labels[k]} </small><b>${esc(row[k])}</b> ${unit(k)}</span>`).join("")
  function form(item={}) {
    const time = new Intl.DateTimeFormat("zh-CN",{timeZone:"Asia/Shanghai",hour12:false,hour:"2-digit",minute:"2-digit"}).format(new Date())
    const date = item.date || current.date
    return `<section class="mon-editor"><h2>${item.id?"编辑测量":"记录一次测量"}</h2>
      <form id="mon-entry" data-id="${item.id||""}">
      <div class="fields">${input("date","测量日期",date,'required type="date" max="'+today()+'"')}
      ${input("time","时间 · 北京时间",item.id ? item.time : (date===today()?time:""),'type="time"')}</div>
      ${field("context","测量场景",contexts,item.context || current.context || "morning")}
      <div class="fields">${Object.entries(labels).map(([k,v])=>input(k,v+" · "+unit(k),item[k],
        'type="number" placeholder="选填" min="0" step="'+(unit(k)==="mmol/L"?"0.001":"1")+'"')).join("")}</div>
      ${input("note","备注",item.note,'maxlength="500" placeholder="如训练内容、餐后间隔"')}
      <div class="row">${submit(item.id ? "保存修改":"保存测量")}${item.id?btn("mon-cancel","取消"):""}</div>
      <small>至少填写一项。血脂和血糖仅接受 mmol/L，其他单位请先核对原报告。</small></form></section>`
  }

  function trend(rows,key) {
    const series = rows.filter(r=>r[key]!=null).reverse()
    if (!series.length) return empty("这个区间还没有该指标，试试其他场景或日期。")
    const nums=series.map(r=>Number(r[key]))
    const low=Math.min(...nums), high=Math.max(...nums)
    const avg=(nums.reduce((a,b)=>a+b,0)/nums.length).toFixed(2)
    const latest=series.at(-1)
    const path=series.map((r,i)=>{
      const x=series.length===1?200:12+376*i/(series.length-1)
      const y=high===low?65:112-94*(nums[i]-low)/(high-low)
      return {x,y,title:r.date+" "+(r.time||"")+" · "+nums[i]}
    })
    return `<div class="mon-head"><div><small>最新 · ${esc(latest.date)}</small><div class="mon-value">${esc(latest[key])} <small>${unit(key)}</small></div></div>
        <div><small>平均值</small><strong>${avg}</strong></div><div><small>测量次数</small><strong>${series.length}</strong></div></div>
        <svg class="mon-chart" viewBox="0 0 400 130" role="img" aria-label="${labels[key]} 按测量顺序变化，最小 ${low}，最大 ${high}">
        <path d="M0 18H400 M0 65H400 M0 112H400" stroke="#d7e9df" stroke-dasharray="4 5"/>
        <polyline fill="none" stroke="#147765" stroke-linejoin="round" stroke-width="2.5" points="${path.map(p=>p.x+","+p.y).join(" ")}"/>
        ${path.map(p=>`<circle cx="${p.x}" cy="${p.y}" r="3.5" fill="#fff" stroke="#147765" stroke-width="2"><title>${esc(p.title)}</title></circle>`).join("")}</svg>
        <div class="mon-caption"><small>${esc(series[0].date)}</small><small>范围 ${low} – ${high}</small><small>${esc(latest.date)}</small></div>
        <small>横轴按记录顺序排列，未填值不参与统计。</small>`
  }

  function exercisePair(rows,key) {
    if(current.context) return ""
    const dates = new Map()
    for(const r of rows) {
      if(!["before_exercise","after_exercise"].includes(r.context)) continue
      if(!dates.has(r.date)) dates.set(r.date, {before_exercise:[],after_exercise:[]})
      dates.get(r.date)[r.context].push(r)
    }
    for(const [day,group] of dates) {
      if(group.before_exercise.length!==1 || group.after_exercise.length!==1) continue
      const a=group.before_exercise[0], b=group.after_exercise[0]
      if(!a.time || !b.time || a.time>=b.time || a[key]==null || b[key]==null) continue
      const change=Math.round((b[key]-a[key])*1000)/1000
      return '<section id="mon-compare"><h2>运动前后 · '+esc(day)+'</h2><p>'+labels[key]+
        '　'+esc(a.time)+'　'+esc(a[key])+' → '+esc(b.time)+'　'+esc(b[key])+' '+unit(key)+
        '</p><b>变化 '+(change>0?"+":"")+change+' '+unit(key)+'</b>'+
        '<p>仅对照同日唯一且时间明确的一组读数，未关联具体训练。差值不能说明因果关系。</p></section>'
    }
    return ""
  }

  function list() {
    const rows = readings.entries
    const items = rows.slice(page*10,page*10+10)
    return `<div class="row"><h2>测量明细 · ${rows.length} 条</h2></div>
       ${items.map(r=>`<article class="mon-row"><div class="mon-caption"><b>${esc(r.date)}　${esc(r.source==="daily"?"单项时间未注明":r.time||"")} · ${esc(contexts[r.context]||"未注明")}</b>
       <small>${esc(names[r.source])}</small></div>
       <div class="mon-values">${values(r)}</div>
       ${r.note ? "<p>"+esc(r.note)+"</p>":""}
       ${(r.flags||[]).map(flag=>'<span class="mon-flag">'+esc(flag)+'</span>').join("")}
       ${r.source==="manual"?'<div class="row">'+btn("mon-edit","编辑",r.id)+btn("mon-remove","删除",r.id,"danger")+'</div>':""}</article>`).join("")||empty("尚无记录。可以先填写一项实测数据。")}
       <div class="row">${page?btn("mon-page","上一页",page-1):""}${rows.length>(page+1)*10?btn("mon-page","下一页",page+1):""}</div>`
  }

  function render() {
    const k=current.key
    const rows=readings.entries
    const showByContext=k==="glucose"&&!current.context
    const grouped = Object.keys(contexts).filter(c=>rows.some(r=>r.context===c && r[k]!=null))
    const plot=showByContext && grouped.length
      ? grouped.map(c=>`<h3>${contexts[c]}血糖</h3>${trend(rows.filter(r=>r.context===c),k)}`).join("")
      : trend(rows,k)
    view("monitoring","三高监测",`<div class="mon-panel"><form id="mon-filter">
       ${input("date","截至",current.date,'required type="date" max="'+today()+'"')}
       ${field("days","范围",days,String(current.days))}
       ${field("context","场景",{"":"全部场景",...contexts},current.context)}
       ${field("key","趋势指标",labels,k)}${submit("查看")}</form>
       <div class="grid"><div id="mon-form-wrap">${form()}</div>
       <div><section><h2>${labels[k]} · ${contexts[current.context] || "全部场景"}</h2>${plot}
        <p>每次测量单独保存。空腹、餐后和运动前后的血糖分开统计。变化仅供回顾，不能据此判断运动是否安全。</p></section>
       ${exercisePair(rows,k)}<section id="mon-list">${list()}</section></div></div>
       <small>每日记录和已确认报告的读数请到原页面查看来源。此处新增的测量不覆盖原始记录，也不进入原有的每日预测。</small></div>`)
  }
  async function load(next) {
    const params=new URLSearchParams({date:next.date,days:next.days})
    if(next.context) params.set("context",next.context)
    const result=await api("/monitoring?"+params)
    current=next
    readings=result
    page=0
    render()
  }
  async function save(f) {
    const data=Object.fromEntries(new FormData(f))
    if(f.id==="mon-filter") return load(data)
    const id=f.dataset.id
    for (const k of Object.keys(labels)) data[k]=data[k]?Number(data[k]):null
    if (!Object.keys(labels).some(k=>data[k]!=null)) throw Error("请至少填入一项测量值")
    data.time=data.time||null
    await api("/monitoring"+(id?"/"+id:""),id?"PUT":"POST",data)
    const key=data[current.key]!=null ? current.key : Object.keys(labels).find(k=>data[k]!=null)
    current={...current,date:data.date,key,context:current.context===data.context?current.context:""}
    view("monitoring","三高监测",empty("已经保存，正在更新列表…"))
    try { await load(current) }
    catch (_) {
      if(!authorized) return
      view("monitoring","三高监测",empty("测量已保存，列表刷新失败。无需再次提交。")+btn("mon-refresh","重新加载列表"))
      return
    }
    notice("测量已保存")
  }
  async function action(act,id) {
    if(act==="mon-refresh") return load(current)
    if(act==="mon-page"){
      page=Number(id)
      $("#mon-list").innerHTML=list()
      $("#mon-list").scrollIntoView({block:"start"})
    }
    if(act==="mon-edit"||act==="mon-cancel"){
      const r=readings.entries.find(r=>r.source==="manual"&&String(r.id)===id)
      $("#mon-form-wrap").innerHTML=form(r)
      $("#mon-form-wrap").scrollIntoView({block:"start"})
    }
    if(act==="mon-remove"&&confirm("删除这条手工测量？")){
      await api("/monitoring/"+id,"DELETE")
      await load(current)
    }
  }
  return {load,save,action}
})()
function monitoring(date) { return monitorUI.load({date,days:30,key:"systolic_pressure",context:""}) }
function monitoringSubmit(form) { return monitorUI.save(form) }
function monitoringAction(act,id) { return monitorUI.action(act,id) }
