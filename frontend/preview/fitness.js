// Classic script. The preview owns authentication, navigation, and the busy/error UI.
async function fitness() { return fitnessPage.open() }
async function fitnessAction(act, id, element) { return fitnessPage.action(act, id, element) }
async function fitnessSubmit(form) { return fitnessPage.save(form) }

const fitnessPage = (() => {
  const modes = {
    per_side:"双侧 · 每侧重量", total:"总重量", single:"单侧 · 每组一侧",
    bodyweight:"自重 · 只填额外负重", assisted:"助力 · 不计容量", timed:"计时 · 不计容量"
  }
  const intensities = {
    general:"常规力量", vigorous:"高强度力量", circuit:"循环训练",
    walk:"步行", run:"跑步", cycle:"骑行", swim:"游泳"
  }
  const cardio = type => ["walk","run","cycle","swim"].includes(type)
  const dayName = n => "周" + "一二三四五六日"[n-1]
  const weekday = date => new Date(date + "T00:00:00Z").getUTCDay() || 7
  const shift = (date, days) => new Date(Date.parse(date) + days * 86400000).toISOString().slice(0,10)
  const num = value => value == null ? "—" : Number(value).toLocaleString("zh-CN", {maximumFractionDigits:2})
  const button = (act, label, id = "", cls = "") => btn("fit-"+act,label,id,cls)
  const select = (name,label,choices,value) =>
    `<label>${label}<select name="${name}">${options(choices,value)}</select></label>`
  const numeric = (name,label,value,min=0,extra="") =>
    input(name,label,value,`type="number" step="any" min="${min}" ${extra}`)
  const dateInput = (name,label,date) => input(name,label,date,`type="date" max="${today()}" required`)
  const stat = (label,value,unit="") =>
    `<div><small>${label}</small><b>${num(value)} <em>${unit}</em></b></div>`
  const stats = (...items) => `<div class="fit-stats">${items.map(values => stat(...values)).join("")}</div>`
  const requireText = (value,label) => {
    if (!value.trim()) throw Error("请填写" + label)
    return value.trim()
  }
  const library = () => typeof EXERCISES === "undefined" ? [] : EXERCISES
  const tabs = {train:"训练", body:"体重与能量", history:"训练历史", plans:"周计划"}
  // Keep custom favorites only in memory and drop them on a change of login.
  let owner, favorites = [], state, timer
  const root = () => $("#fit-page")

  function draw(tab, html) {
    clearInterval(timer)
    view("fitness", "运动与减脂", `<div id="fit-page">
      <div class="fit-tabs" role="group" aria-label="运动与减脂">
        ${Object.entries(tabs).map(([id,label]) => button("tab",label,id,id===tab?"active":"")).join("")}
      </div>${html}</div>`)
    root().addEventListener("input",onInput)
    root().addEventListener("change",onChange)
    root().querySelectorAll(".fit-tabs .active").forEach(el => el.setAttribute("aria-current","page"))
  }

  async function open() {
    if (owner !== token) {
      owner = token
      favorites = []
      state = null
    }
    if (!leaveEditor()) return
    await load("train",today())
  }

  function leaveEditor() {
    return !$("#fit-editor") || confirm("离开后将放弃本次未保存的编辑，确定离开？")
  }

  function dates(date) {
    return `<form id="fit-date" class="fit-bar">
      <input name="date" aria-label="查看日期" type="date" value="${esc(date)}" max="${today()}" required>
      ${submit("查看")}${button("today","今天")}${btn("monitoring","查看三高",date)}
    </form>`
  }

  async function load(tab, date, extra={}) {
    const next = {tab,date, days:30, ...extra}
    if (tab==="history") {
      next.query = extra.query || {start_date:shift(date,-29), end_date:date, exercise:""}
      next.list = await workouts(next.query)
      next.page = 1
    } else {
      if (tab!=="plans") next.overview = await api(`/fitness/overview?date=${date}&days=${next.days}`)
      if (tab!=="body") {
        next.plans = (await api("/fitness/plans?date="+(tab==="plans" ? today() : date))).items
        if (tab==="train") next.list = await workouts({start_date:date,end_date:date})
      }
    }
    state = next
    render()
  }

  function render() {
    const {tab,date} = state
    if (tab==="train") draw(tab,dates(date) + training())
    if (tab==="body") draw(tab,dates(date) + body())
    if (tab==="plans") draw(tab,plans())
    if (tab==="history") draw(tab,history())
  }

  // PRs and daily chart points cover the entire interval, including older pages.
  async function workouts({start_date,end_date,exercise}) {
    const query = new URLSearchParams({start_date,end_date})
    if (exercise) query.set("exercise",exercise)
    const page = n => api(`/fitness/workouts?${query}&page=${n}&page_size=50`)
    const result = await page(1)
    for (let n=2; result.items.length<result.total; n++) {
      const more = await page(n)
      if (!more.items.length) throw Error("训练记录有变动，请重新查询")
      result.items.push(...more.items)
    }
    return result
  }

  function training() {
    const {date, overview:o, list, plans} = state
    const plan = plans.find(p=>p.weekday===weekday(date))
    const s = list.summary
    const week = Array.from({length:7},(_,i)=>{
      const d = shift(date,i-6)
      const trained = o.training_dates.includes(d)
      return `<button type="button" data-act="fit-day" data-id="${d}" class="${trained?"trained":""}"
        aria-label="${d} ${trained?"已训练":"无训练"}" ${d===date?'aria-current="date"':""}>
        ${dayName(weekday(d))}<b>${d.slice(-2)}</b></button>`
    }).join("")
    return `<div class="fit-pair">
      <section class="fit-hero">
        <div class="row"><h2>${date===today()?"今天":date} · 训练概览</h2><small>${num(s.count)} 次训练</small></div>
        ${stats(["训练时长",s.duration_min,"分钟"],["训练容量",s.volume_kg,"kg"],["活动消耗",s.active_kcal,"kcal"])}
        <div class="fit-week">${week}</div><small>亮点表示当天有训练记录</small>
      </section>
      <section class="fit-start"><div class="row"><h2>${dayName(weekday(date))}计划</h2>${button("tab","管理计划","plans","fit-link")}</div>
        ${plan ? `<b>${esc(plan.name)}</b><p>${esc(plan.exercises.map(e=>e.name+" × "+e.sets.length+" 组").join("、"))}</p>
          ${button("use-plan","按计划训练",plan.weekday,"primary")}` : "<p>当天没有安排动作，可以直接记录力量训练或有氧运动。</p>"}
        <div class="row">${button("new","＋ 力量训练","general",plan?"":"primary")}${button("new","＋ 有氧运动","walk")}</div>
      </section></div>
      <section><div class="row"><h2>当日记录 · ${num(s.sets_count)} 组</h2>${button("tab","查看历史","history","fit-link")}</div>
        ${list.items.map(record).join("") || empty("还没有训练记录。完成训练后，这里会显示组数、容量和估算消耗。")}</section>`
  }

  function plans() {
    return `<section><h2>每周训练计划</h2><p>从今天起生效。每周按星期重复，开始训练后勾选实际完成的组。</p>
      ${Array.from({length:7},(_,i)=>{
        const day = i+1, p = state.plans.find(item=>item.weekday===day)
        return `<div class="row fit-plan"><strong>${dayName(day)}</strong>
          <div>${p ? `<b>${esc(p.name)}</b><small>${esc(p.exercises.map(e=>e.name+" × "+e.sets.length+" 组").join("、"))}</small>` : "<small>未安排</small>"}</div>
          ${button("plan",p?"编辑":"＋ 安排",day)}${p?button("remove-plan","清空",day,"danger"):""}</div>`
      }).join("")}</section>`
  }

  function describeSet(mode,s) {
    if (mode==="timed") return num(s.seconds)+" 秒" +
      (s.weight_kg ? " · "+num(s.weight_kg)+" kg" : "") + (s.reps ? " · "+num(s.reps)+" 次" : "")
    const load = (mode==="assisted"?"助力 ":mode==="bodyweight"?"+":"") + num(s.weight_kg)+" kg"
    return load + (mode==="per_side"?" × 2":"") + " × " + num(s.reps)+" 次" +
      (s.seconds!=null?" · "+num(s.seconds)+" 秒":"")
  }

  function record(w) {
    return `<article class="fit-record">
      <div class="row"><h3>${esc(w.name)}</h3><small>${esc(w.date)} · ${esc(intensities[w.intensity])}</small></div>
      <div class="fit-facts">${num(w.duration_min)} 分钟 ${w.distance_km!=null?" · "+num(w.distance_km)+" km":""}
        ${w.heart_rate?"平均心率 "+num(w.heart_rate):""}${w.speed_kmh?" · "+num(w.speed_kmh)+" km/h · 坡度 "+num(w.grade_pct)+"%":""} · ${num(w.sets_count)} 组 · ${num(w.volume_kg)} kg · 活动 ${num(w.active_kcal)} kcal</div>
      <details><summary>训练详情${w.exercises.length?" · "+esc(w.exercises.map(e=>e.name).join("、")):""}</summary>
        <p>体重 ${num(w.weight_kg)} kg · MET ${num(w.met)} · 估算总消耗 ${num(w.gross_kcal)} kcal</p>
        ${w.exercises.map(e=>`<b>${esc(e.name)} · ${esc(modes[e.mode])} ${esc(e.equipment)}</b>
          <ol>${e.sets.map(s=>`<li>${describeSet(e.mode,s)}${s.rest_seconds!=null?" · 休息 "+num(s.rest_seconds)+" 秒":""}
            ${s.rpe!=null?" · RPE "+num(s.rpe):""} ${esc(s.note)}</li>`).join("")}</ol>`).join("")}
        ${w.note?`<p>${esc(w.note)}</p>`:""}</details>
      <div class="row">${button("copy","再练一次",w.id)}${button("edit","编辑",w.id)}${button("delete","删除",w.id,"danger")}</div>
    </article>`
  }

  // Dates are spaced by calendar day. Missing measurements never become zeroes.
  function graph(rows,key,label,unit,average=false) {
    const points = rows.filter(r=>r[key]!=null)
    if (!points.length) return empty("所选时段暂无"+label+"记录")
    const values = points.flatMap(r=>average && r.avg7_kg!=null ? [r[key],r.avg7_kg] : [r[key]]).map(Number)
    const min = Math.min(...values), max = Math.max(...values)
    const first = points[0].date, last = points.at(-1).date
    const x = r => first===last ? 200 : 8 + 384*(Date.parse(r.date)-Date.parse(first))/(Date.parse(last)-Date.parse(first))
    const y = value => min===max ? 54 : 96-84*(value-min)/(max-min)
    function series(field) {
      const list = points.filter(r=>r[field]!=null)
      return `<g class="${field===key?"fit-data":"fit-avg"}">
        <polyline points="${list.map(r=>x(r)+","+y(r[field])).join(" ")}"/>
        ${list.map(r=>`<circle cx="${x(r)}" cy="${y(r[field])}" r="${list.length>60?1.6:3}">
          <title>${esc(r.date)} · ${num(r[field])} ${unit}</title></circle>`).join("")}</g>`
    }
    return `<figure class="fit-chart"><figcaption>${label} · ${num(min)} – ${num(max)} ${unit}
      ${average?'<span>7 日均值</span>':""}</figcaption>
      <svg viewBox="0 0 400 108" role="img" aria-label="${label}趋势">
        <path d="M8 12H392M8 54H392M8 96H392" stroke="var(--line)" stroke-dasharray="4 4"/>
        ${series(key)}${average?series("avg7_kg"):""}</svg>
      <small>${esc(first)}<span>${first===last?"":esc(last)}</span></small></figure>`
  }

  function body() {
    const {overview:o,days,date} = state
    const m = o.measurements.find(r=>r.date===date)
    const own = m?.source==="fitness"
    const metrics = {weight_kg:["体重","kg"],waist_cm:["腰围","cm"],body_fat_pct:["体脂率","%"],bmi:["BMI",""]}
    const g = o.goal
    return `<div class="fit-pair">
      <section><div class="row"><h2>身体趋势</h2>
        ${[7,30,90,366].map(n=>button("days",n+" 天",n,n===days?"active":"")).join("")}</div>
        ${stats(["参考体重",o.weight_kg,"kg"],["当日 BMI",m?.bmi],["7 日均重",m?.avg7_kg,"kg"])}
        <div class="fit-charts">${Object.entries(metrics).map(([key,[label,unit]])=>
          key==="weight_kg" || o.measurements.some(r=>r[key]!=null) ?
            graph(o.measurements,key,label,unit,key==="weight_kg") : "").join("")}</div>
        <details><summary>测量明细 · ${o.measurements.length} 天</summary><div class="scroll">
          <table><thead><tr><th>日期</th><th>来源</th><th>体重 kg</th><th>7 日均重</th><th>身高 cm</th><th>BMI</th><th>腰围 cm</th><th>体脂 %</th></tr></thead>
          <tbody>${[...o.measurements].reverse().map(r=>`<tr><td>${button("day",r.date,r.date,"fit-link")}</td>
            <td>${r.source==="daily"?"每日记录":"健身"}</td>${["weight_kg","avg7_kg","height_cm","bmi","waist_cm","body_fat_pct"].map(k=>"<td>"+num(r[k])+"</td>").join("")}</tr>`).join("")}</tbody></table>
        </div></details>
      </section>
      <div><section><div class="row"><h2>记录测量</h2><small>${date}</small></div>
        <p>${own?"已记录健身测量，可更新或删除。":m?.source==="daily"?"每日记录体重 "+num(m.weight_kg)+" kg（只读）。可另存当天健身测量。":"参考体重和身高可能来自健康档案，请填写实测值。"}</p>
        <form id="fit-measurements"><div class="fields">
          ${numeric("weight_kg","体重 · kg",own?m.weight_kg:"",20,"max=300 required")}
          ${numeric("height_cm","身高 · cm",own?m.height_cm:"",80,`max=240 placeholder="参考 ${num(o.height_cm)}"`)}
          ${numeric("waist_cm","腰围 · cm",own?m.waist_cm:"",20,"max=300")}
          ${numeric("body_fat_pct","体脂率 · %",own?m.body_fat_pct:"",1,"max=90")}
        </div><div class="row">${submit("保存测量")}${own?button("remove-measurement","删除测量","","danger"):""}</div></form>
      </section>
      <section><div class="row"><h2>体重目标</h2>${g?`<strong>${num(g.progress_pct)}%</strong>`:""}</div>
        ${g?`<p>${esc(g.start_date)} 至 ${esc(g.target_date)} · ${num(g.start_kg)} → ${num(g.target_kg)} kg</p>
          <progress aria-label="目标进度" max="100" value="${Number(g.progress_pct)}"></progress>`:""}
        ${date===today()?`<form id="fit-goal">
          <small>保存后从今天重新计算进度，支持减重或增重。</small>
          <div class="fields">${numeric("start_kg","起始体重 · kg",o.weight_kg??g?.start_kg,20,"max=300 required")}
            ${numeric("target_kg","目标体重 · kg",g?.target_kg,20,"max=300 required")}</div>
          ${input("target_date","目标日期",g?.target_date,`type="date" min="${shift(today(),1)}" required`)}
          <div class="row">${submit("保存目标")}${g?button("remove-goal","取消目标","","danger"):""}</div>
        </form>`:button("today","回到今天设置目标")}</section></div></div>
      <section id="fit-energy-card">${energyCard()}</section>`
  }

  function energyCard(baseline=state.overview.energy.baseline_kcal) {
    const {date,overview:{energy:e}} = state
    const missing = [
      !e.complete && "尚未确认饮食记录完整", e.missing_meal_calories && "请补全当天饮食和热量",
      !(e.baseline_kcal>0) && "请填写不含训练的全天消耗"
    ].filter(Boolean)
    return `<div class="row"><h2>当日能量 · kcal</h2><small>${esc(date)}</small>
          ${button("refresh-energy","刷新饮食")}${btn("daily","每日记录",date)}</div>
        ${stats(["饮食摄入",e.intake_kcal],["训练活动消耗",e.active_kcal],["全天消耗（不含训练）",e.baseline_kcal],["估算缺口",missing.length?null:e.deficit_kcal])}
        <p>蛋白质 ${num(e.protein_g)} g　碳水 ${num(e.carbs_g)} g　膳食纤维 ${num(e.fiber_g)} g</p>
        ${missing.length?`<aside>暂不计算缺口 · ${missing.join("，")}</aside>`:"<small>估算缺口 = 不含训练的全天消耗 + 训练活动消耗 − 饮食摄入。负值表示盈余。</small>"}
        ${e.demo_environment?"<p>演示环境可能包含预置餐食。请先到每日记录核对，仅使用测试数据。</p>":""}
        <form class="fit-bar" id="fit-energy">
          ${numeric("baseline_kcal","全天消耗（不含训练）· kcal",baseline,1,"max=30000 required")}
          ${check("complete","确认当天饮食已完整记录",e.complete,e.missing_meal_calories?"disabled":"")}${submit("保存能量记录")}
        </form>`
  }

  // A revision belongs to the meals on screen. Never replay a stale confirmation.
  async function reloadEnergy(baseline,conflict=false) {
    const {date,overview} = state
    const card = $("#fit-energy-card")
    if (conflict) {
      overview.energy = {...overview.energy,complete:false,deficit_kcal:null,meal_revision:null}
      card.innerHTML = energyCard(baseline)
    }
    const {energy} = await api(`/fitness/overview?date=${date}&days=1`)
    if (typeof energy.meal_revision!=="string") throw Error("未获取到饮食版本，请刷新饮食后重试")
    const changed = conflict || energy.meal_revision!==overview.energy.meal_revision
    overview.energy = changed ? {...energy,complete:false,deficit_kcal:null} : energy
    card.innerHTML = energyCard(baseline)
    if (changed) notice("饮食已变更，已保留输入的消耗。请核对饮食后重新确认并保存。",true)
    else notice("已刷新当天饮食")
  }

  function history() {
    const {query:q,list:{items,total,summary:s},page} = state
    const daily = new Map(), best = new Map()
    for (const w of items) {
      const d = daily.get(w.date) || {date:w.date,volume_kg:0,active_kcal:0}
      d.volume_kg += Number(w.volume_kg)
      d.active_kcal += Number(w.active_kcal)
      daily.set(w.date,d)
      for (const e of w.exercises) {
        const key = JSON.stringify([e.name,e.mode,e.equipment||""])
        const value = set => e.mode==="timed"?set.seconds:e.mode==="assisted"?-set.weight_kg:set.weight_kg
        for (const set of e.sets) {
          const old = best.get(key)
          if (!old || value(set)>value(old.set) || (value(set)===value(old.set) && set.reps>old.set.reps))
            best.set(key,{date:w.date,name:e.name,equipment:e.equipment,mode:e.mode,set})
        }
      }
    }
    const rows = [...daily.values()].reverse()
    const pages = Math.ceil(total/10)
    return `<section><h2>查询训练记录</h2>
      <form id="fit-history" class="fit-bar">
        ${dateInput("start_date","开始日期",q.start_date)}${dateInput("end_date","结束日期",q.end_date)}
        ${input("exercise","动作全名（可选）",q.exercise,'list="fit-names" placeholder="全部动作"')}
        <datalist id="fit-names">${library().map(e=>`<option value="${esc(e.name)}"></option>`).join("")}</datalist>
        ${submit("查询")}${button("tab","重置","history")}
      </form>
      <small>含首尾最多 366 天。${q.exercise?"已筛选动作，时长和热量按整次训练显示，编辑或复用将载入完整训练。":""}</small>
      ${stats(["训练",s.count,"次"],["容量",s.volume_kg,"kg"],["完成",s.sets_count,"组"],["时长",s.duration_min,"分钟"],["活动消耗",s.active_kcal,"kcal"])}
      ${rows.length?`<div class="fit-charts">${graph(rows,"volume_kg","每日容量","kg")}${graph(rows,"active_kcal","活动消耗","kcal")}</div>`:""}
    </section>
    ${best.size?`<section><h2>区间个人最佳 · PR</h2>
      <small>按动作、器械与计重方式分开比较。取最大输入重量、最小助力或最长时间，同重量取最多次数。</small>
      <div class="fit-pr">${Array.from(best.values(),r=>`<div><strong>${esc(r.name)}</strong> · ${esc(r.equipment||"未标器械")} · ${esc(modes[r.mode])}
        <b>${describeSet(r.mode,r.set)}</b><small>${esc(r.date)}</small></div>`).join("")}</div></section>`:""}
    <section><h2>训练明细 · ${num(total)} 次</h2>
      ${items.slice((page-1)*10,page*10).map(record).join("") || empty("该时段没有匹配的训练，请调整日期或核对动作全名。")}
      ${pages>1?`<div class="row">${page>1?button("page","上一页",page-1):""}第 ${page} / ${pages} 页${page<pages?button("page","下一页",page+1):""}</div>`:""}
    </section>`
  }

  function setRow(s={}, done=false) {
    return `<div class="fit-set">
      <span class="fit-index"></span>
      ${state.editor.day?"":check("done","完成",done)}
      ${numeric("weight_kg","重量 kg",s.weight_kg,0,"max=2000")}
      ${numeric("reps","次数",s.reps,0,"max=10000")}
      ${numeric("seconds","时长 秒",s.seconds,0,"max=86400")}
      ${numeric("rest_seconds","休息 秒",s.rest_seconds,0)}
      ${numeric("rpe","RPE",s.rpe,1,"max=10")}
      ${input("note","组备注",s.note)}
      ${button("remove-set","删组","","danger")}
    </div>`
  }

  function exerciseRow(e={}, done=false) {
    return `<fieldset class="fit-exercise">
      <div class="fit-ex-head">
        ${input("name","动作名称",e.name,'placeholder="自定义动作"')}
        ${select("mode","计重方式",modes,e.mode||"total")}
        ${input("equipment","器械（可选）",e.equipment)}
        <div class="row">${button("favorite","☆ 收藏")}${button("remove-exercise","移除","","danger")}</div>
      </div>
      <div class="fit-sets">${(e.sets || [{}]).map(s=>setRow(s,done)).join("")}</div>
      <div class="row">${button("add-set","＋ 一组")}${button("copy-set","复制末组")}
        ${state.editor.day?"":button("all","全部完成")}</div>
    </fieldset>`
  }

  function editor(source,day,editId) {
    state.editor = {day,editId,elapsed:0,started:0,rest:0}
    const type = source.intensity || "general"
    const groups = [...new Set(library().map(e=>e.group))]
    const editing = editId!=null
    draw(state.tab,`<section id="fit-editor"><div class="row">
      <h2>${day?dayName(day)+"训练计划":editing?"编辑训练":"记录训练"}</h2>
      ${button("cancel","取消")}</div>
      <form id="${day?"fit-plan":"fit-workout"}" novalidate autocomplete="off">
        <div class="fit-basics">
          ${input("name",day?"计划名称":"训练名称",source.name ?? intensities[type], "required")}
          ${day?"":`${dateInput("date","训练日期",source.date || state.date)}
            ${select("intensity","类型与强度",intensities,type)}
            ${numeric("weight_kg","体重 · kg",source.weight_kg??state.overview?.weight_kg,20,"max=300 required")}
            ${numeric("duration_min","训练时长 · 分钟",source.duration_min,1,"max=1440 required")}
            ${numeric("heart_rate","平均心率 · 次/分",source.heart_rate,1,"max=300")}
            ${numeric("grade_pct","步行或跑步坡度 % · 配合距离估算",source.grade_pct,0,"max=25")}
            ${numeric("distance_km","距离 · km（可选）",source.distance_km,0,"max=5000")}
            ${input("note","训练备注",source.note)}`}
        </div>
        ${day?"":`<div class="row fit-clock">
          <output id="fit-elapsed">00:00</output>${button("clock","开始计时")}${button("use-time","填入时长")}
          ${button("reset","重置")}<span id="fit-rest">组间休息</span>
          ${button("rest","60 秒",60)}${button("rest","90 秒",90)}${button("rest","结束",0)}
        </div>`}
        <div class="fit-guide">${day?"计划中的所有组都会保存。":"只保存勾选完成的组。有氧运动可以不加动作。"}
          双侧填每侧重量，单侧每组只记一侧，自重只填额外负重。计时组必填秒数，重量和次数可留空。助力和计时不计容量。RPE 为主观用力程度（1–10）。</div>
        <div id="fit-exercises">${(source.exercises||[]).map(e=>exerciseRow(e,editing)).join("")}</div>
        <div class="fit-picker">
          <div class="row"><h3>添加动作</h3>${button("custom","＋ 自定义")}</div>
          <div class="fields"><select id="fit-group" aria-label="部位筛选"><option value="">所有部位</option>
            <option value="star">我的收藏</option>${groups.map(g=>`<option>${esc(g)}</option>`).join("")}</select>
            <input aria-label="搜索动作或器械" placeholder="搜索动作或器械" id="fit-search" type="search"></div>
          <div id="fit-library"></div><small>可在动作上点收藏，本次登录期间可用。</small>
        </div>
        <div class="row fit-save"><strong id="fit-total" aria-live="polite"></strong>
          ${submit(day?"保存周计划":editing?"更新训练":"保存训练")}</div>
      </form></section>`)
    $("#fit-search").addEventListener("keydown",event=>{
      if (event.key==="Enter") event.preventDefault()
    })
    showLibrary()
    updateEditor()
    if (!day) timer = setInterval(tick,500)
  }

  function showLibrary() {
    const group = $("#fit-group").value
    const search = $("#fit-search").value.trim().toLowerCase()
    state.editor.choices = (group==="star"?favorites:library()).filter(e=>
      (!group||group==="star"||group===e.group) && (e.name+" "+(e.equipment||"")).toLowerCase().includes(search))
    $("#fit-library").innerHTML = state.editor.choices.map((e,i)=>button("add-exercise",e.name,i)).join("") ||
      empty(group==="star"?"没有匹配的收藏，可先添加动作再收藏。":"没有匹配项，可添加自定义动作。")
  }

  const field = (el,key) => el.querySelector(`[name="${key}"]`)
  const val = (el,key) => field(el,key).value.trim()
  const blocks = () => Array.from($("#fit-exercises").children)
  const sets = el => Array.from(el.querySelectorAll(".fit-set"))
  const selected = row => state.editor.day || field(row,"done").checked
  const favoriteIndex = el => favorites.findIndex(e=>["name","mode","equipment"].every(key=>e[key]===val(el,key)))

  function updateEditor() {
    let count=0, volume=0
    for (const ex of blocks()) {
      const mode = val(ex,"mode")
      ex.dataset.mode = mode
      ex.querySelector('[data-act="fit-favorite"]').textContent = favoriteIndex(ex)<0?"☆ 收藏":"★ 已收藏"
      for (const row of sets(ex).filter(selected)) {
        count++
        if (mode!=="assisted" && mode!=="timed")
          volume += Number(val(row,"weight_kg")) * Number(val(row,"reps")) * (mode==="per_side"?2:1)
      }
    }
    $("#fit-total").textContent = (state.editor.day?"计划":"已完成")+" "+count+" 组 · "+num(volume)+" kg"
  }

  function onInput({target}) {
    if (!target.closest("#fit-editor")) return
    if (target.id==="fit-search") return showLibrary()
    if (target.closest(".fit-exercise")) updateEditor()
  }

  function onChange({target}) {
    if (target.id==="fit-group") showLibrary()
    if (target.name==="intensity") {
      const name = field(target.form,"name")
      if (Object.values(intensities).includes(name.value)) name.value=intensities[target.value]
    }
    if (target.name==="done" && target.checked) {
      const seconds = Number(val(target.closest(".fit-set"),"rest_seconds"))
      if (seconds>0) startRest(seconds)
    }
    if (target.closest(".fit-exercise")) updateEditor()
  }

  const elapsed = ed => ed.elapsed + (ed.started?Date.now()-ed.started:0)
  const clock = n => [Math.floor(n/60),n%60].map(i=>String(i).padStart(2,"0")).join(":")
  function tick() {
    if (!$("#fit-elapsed")) return clearInterval(timer)
    const ed = state.editor
    $("#fit-elapsed").textContent = clock(Math.floor(elapsed(ed)/1000))
    const left = Math.ceil((ed.rest-Date.now())/1000)
    $("#fit-rest").textContent = !ed.rest?"组间休息":left>0?"休息 "+clock(left):"休息结束"
  }
  function startRest(seconds) {
    state.editor.rest = seconds ? Date.now()+seconds*1000 : 0
    tick()
  }

  function editAction(act,id,el) {
    const ed = state.editor, ex = el.closest(".fit-exercise")
    switch (act) {
      case "clock":
        ed.elapsed = elapsed(ed)
        ed.started = ed.started?0:Date.now()
        el.textContent = ed.started?"暂停":"继续"
        return tick()
      case "reset":
        ed.started = ed.elapsed = ed.rest = 0
        $('[data-act="fit-clock"]').textContent = "开始计时"
        return tick()
      case "use-time":
        if (elapsed(ed)<1000) throw Error("请先开始计时")
        field($("#fit-workout"),"duration_min").value = Math.max(1,Math.round(elapsed(ed)/60000))
        return
      case "rest": return startRest(Number(id))
      case "favorite": {
        const i = favoriteIndex(ex)
        if (i>=0) favorites.splice(i,1)
        else favorites.push({name:requireText(val(ex,"name"),"动作名称"),mode:val(ex,"mode"),equipment:val(ex,"equipment")})
        showLibrary()
        break
      }
      case "custom": case "add-exercise": {
        const list = $("#fit-exercises")
        list.insertAdjacentHTML("beforeend",exerciseRow(act==="custom"?{name:$("#fit-search").value}:ed.choices[id]))
        list.lastElementChild.scrollIntoView({block:"nearest"})
        break
      }
      case "remove-exercise": ex.remove(); break
      case "remove-set": el.closest(".fit-set").remove(); break
      case "add-set": case "copy-set": {
        const last = sets(ex).at(-1), copy = {}
        if (last && act==="copy-set") last.querySelectorAll("input:not([type=checkbox])").forEach(x=>copy[x.name]=x.value)
        ex.querySelector(".fit-sets").insertAdjacentHTML("beforeend",setRow(copy))
        break
      }
      case "all": sets(ex).forEach(row=>field(row,"done").checked=true); break
    }
    updateEditor()
  }

  function number(el,key,label,min=0,integer=false) {
    const value = val(el,key)
    if (!value || !Number.isFinite(Number(value)) || Number(value)<min || !field(el,key).validity.valid || (integer&&!Number.isInteger(Number(value))))
      throw Error("请检查"+label+(integer?"，应为整数":""))
    return Number(value)
  }

  function readExercises() {
    const exercises = []
    for (const ex of blocks()) {
      const rows = sets(ex).filter(selected)
      if (!rows.length) {
        if (state.editor.day) throw Error("每个计划动作至少添加一组")
        continue
      }
      const name = requireText(val(ex,"name"),"动作名称"), mode = val(ex,"mode")
      const data = {name,mode,sets:[]}
      if (val(ex,"equipment")) data.equipment = val(ex,"equipment")
      for (const row of rows) {
        // Number inputs expose malformed text as an empty value, even with novalidate.
        if (["weight_kg","reps","seconds","rest_seconds","rpe"].some(key=>field(row,key).validity.badInput))
          throw Error("请检查"+name+"组内的数字格式")
        const timed = mode==="timed"
        const s = {
          weight_kg:(timed || mode==="bodyweight") && !val(row,"weight_kg") ? 0 : number(row,"weight_kg",name+"重量"),
          reps:timed && !val(row,"reps") ? 0 : number(row,"reps",name+"次数",timed?0:1,true)
        }
        if (timed || val(row,"seconds")) s.seconds = number(row,"seconds",name+"组时长",timed?1:0,true)
        if (val(row,"rest_seconds")) s.rest_seconds = number(row,"rest_seconds","休息秒数",0,true)
        if (val(row,"rpe")) s.rpe = number(row,"rpe","RPE")
        if (val(row,"note")) s.note = val(row,"note")
        data.sets.push(s)
      }
      exercises.push(data)
    }
    return exercises
  }

  async function refresh(message,tab=state.tab,date=state.date) {
    const extra = tab==="history"?{query:state.query}:{days:state.days}
    try {
      await load(tab,date,extra)
      notice(message)
    } catch (err) {
      if (root()) {
        state = {tab,date,...extra}
        draw(tab,button("reload","重新加载"))
        throw Error(message+"，刷新失败，请重新加载。"+err.message)
      }
      throw err
    }
  }

  async function savePlan(day,item) {
    const items = state.plans.filter(p=>p.weekday!==day)
    if (item) items.push(item)
    items.sort((a,b)=>a.weekday-b.weekday)
    await api("/fitness/plans","PUT",{items})
    await refresh("周计划已保存，今天起生效")
  }

  async function save(form) {
    const {date,tab,days} = state
    const data = Object.fromEntries(new FormData(form))
    switch (form.id) {
      case "fit-date": return load(tab,data.date,{days})
      case "fit-history": {
        const {start_date,end_date} = data
        if (start_date>end_date || shift(start_date,365)<end_date) throw Error("请按先后顺序选择日期，含首尾最多 366 天")
        data.exercise = data.exercise.trim()
        return load(tab,date,{query:data})
      }
      case "fit-plan": {
        const weekday = state.editor.day, exercises = readExercises()
        if (!exercises.length) throw Error("请为计划添加动作")
        return savePlan(weekday,{weekday,name:requireText(val(form,"name"),"计划名称"),exercises})
      }
      case "fit-workout": {
        // Set fields repeat the workout's names. Read the header separately.
        const head = form.querySelector(".fit-basics"), intensity = val(head,"intensity")
        const payload = {
          name:requireText(val(head,"name"),"训练名称"), date:val(head,"date"), intensity,
          weight_kg:number(head,"weight_kg","体重",20), duration_min:number(head,"duration_min","训练分钟数",1,true),
          exercises:readExercises()
        }
        if (!field(head,"date").validity.valid) throw Error("请填写有效的训练日期，不能选择未来")
        if (!payload.exercises.length && !cardio(intensity)) throw Error("请添加动作并勾选至少一组已完成的训练")
        if(val(head,"heart_rate"))payload.heart_rate=number(head,"heart_rate","平均心率",1,true)
        if(val(head,"grade_pct"))payload.grade_pct=number(head,"grade_pct","坡度")
        if (val(head,"distance_km") || field(head,"distance_km").validity.badInput)
          payload.distance_km = number(head,"distance_km","距离")
        if (val(head,"note")) payload.note = val(head,"note")
        const id = state.editor.editId
        const saved = await api("/fitness/workouts"+(id!=null?"/"+encodeURIComponent(id):""),id!=null?"PUT":"POST",payload)
        return refresh(`已保存 · ${num(saved.sets_count)} 组 · ${num(saved.volume_kg)} kg · 活动消耗 ${num(saved.active_kcal)} kcal`,"train",saved.date)
      }
      case "fit-measurements": {
        const item = {date,weight_kg:Number(data.weight_kg)}
        for (const key of ["height_cm","waist_cm","body_fat_pct"]) {
          if (data[key]) item[key] = Number(data[key])
          else if (key!=="height_cm" && state.overview.measurements.some(m=>m.date===date && m.source==="fitness" && m[key]!=null))
            item[key] = null
        }
        await api("/fitness/measurements","PUT",item)
        return refresh("已保存测量")
      }
      case "fit-goal": {
        const start_kg = Number(data.start_kg), target_kg = Number(data.target_kg)
        if (start_kg===target_kg) throw Error("起始体重与目标体重不能相同")
        await api("/fitness/goal","PUT",{start_kg,target_kg,target_date:data.target_date})
        return refresh("已保存体重目标")
      }
      case "fit-energy": {
        const {meal_revision,missing_meal_calories} = state.overview.energy
        if (typeof meal_revision!=="string") return reloadEnergy(data.baseline_kcal,true)
        const complete = field(form,"complete").checked
        if (complete && missing_meal_calories) throw Error("请先补齐当天饮食和热量，再刷新饮食")
        try {
          await api("/fitness/energy","PUT",{date,baseline_kcal:Number(data.baseline_kcal),complete,meal_revision})
        } catch (err) {
          if (err.status!==409 && err.code!==409 && Math.floor(err.code/100)!==409) throw err
          return reloadEnergy(data.baseline_kcal,true)
        }
        return refresh("已保存能量记录")
      }
    }
  }

  async function action(act,id,el) {
    const {tab,date,days} = state
    switch (act) {
      case "fit-reload": return load(tab,date,tab==="history"?{query:state.query}:{days})
      case "fit-tab":
        if (leaveEditor()) return load(id,date)
        return
      case "fit-today": return load(tab,today(),{days})
      case "fit-refresh-energy": return reloadEnergy(val($("#fit-energy"),"baseline_kcal"))
      case "fit-day": return load(tab,id,{days})
      case "fit-days": return load(tab,date,{days:Number(id)})
      case "fit-page":
        state.page=Number(id)
        render()
        $(".fit-record")?.scrollIntoView({block:"start"})
        return
      case "fit-cancel":
        if (leaveEditor()) render()
        return
      case "fit-new": return editor({intensity:id})
      case "fit-plan": return editor(state.plans.find(p=>p.weekday===Number(id))||{},Number(id))
      case "fit-use-plan": return editor(state.plans.find(p=>p.weekday===Number(id)))
      case "fit-remove-plan":
        if (confirm("从今天起清空"+dayName(Number(id))+"的训练计划？")) return savePlan(Number(id))
        return
      case "fit-edit": case "fit-copy": case "fit-delete": {
        const match = w=>String(w.id)===String(id)
        let w = state.list.items.find(match)
        if (act==="fit-delete") {
          if (!confirm(`确定删除 ${w.date} 的整次「${w.name}」训练及全部动作？`)) return
          await api("/fitness/workouts/"+encodeURIComponent(id),"DELETE")
          return refresh("已删除训练")
        }
        if (state.query?.exercise) {
          w = (await workouts({start_date:w.date,end_date:w.date})).items.find(match)
          if (!w) throw Error("训练记录已变动，请重新查询")
        }
        if (act==="fit-edit") return editor(w,null,w.id)
        const current = await api("/fitness/overview?date="+today()+"&days=1")
        return editor({name:w.name,date:today(),intensity:w.intensity,weight_kg:current.weight_kg??w.weight_kg,exercises:w.exercises})
      }
      case "fit-remove-measurement":
        if (!state.overview.measurements.some(m=>m.date===date && m.source==="fitness")) return
        if (!confirm("删除 "+date+" 的健身测量？每日记录不受影响。")) return
        await api("/fitness/measurements/"+date,"DELETE")
        return refresh("已删除健身测量")
      case "fit-remove-goal":
        if (date!==today() || !confirm("确定从今天起取消体重目标？")) return
        await api("/fitness/goal","DELETE")
        return refresh("已取消体重目标")
      default: return editAction(act.slice(4),id,el)
    }
  }

  return {open,action,save}
})()
