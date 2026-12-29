async function showReview(day,days=7,target=Number(document.querySelector("#repTarget")?.value)||10) {
  const query="?date="+encodeURIComponent(day)+"&days="+days
  const [{training:t,body:b},r]=await Promise.all(["/fitness/progress","/monitoring/review"].map(path=>api(path+query+(path==="/fitness/progress"?"&target_reps="+target:""))))
  const fields={chest:"胸围 cm",hip:"臀围 cm",thigh:"腿围 cm",arm:"臂围 cm",activity:"活动系数（含训练）",weekly:"周目标次数",protein:"蛋白质目标 g"}
  const values=b.details.find(x=>x.date===day)?.metrics||{}
  const p=r.pairs
  const line=(name,value)=>`<div class="row line"><strong>${esc(name)}</strong><span>${esc(value)}</span></div>`
  view("review","成长分析",`<section>
    <div class="row"><label>截至日期<input id="reviewDay" data-days="${days}" type="date" value="${esc(day)}" max="${today()}"></label>
      ${[7,30,90].map(n=>btn("reviewDays",n+" 天",n,n===days?"primary":"")).join("")}</div>
    <label>每组目标次数<select id="repTarget">${Array.from({length:30},(_,i)=>`<option value="${i+1}" ${target===i+1?"selected":""}>${i+1} 次</option>`).join("")}</select></label>
    <p>${r.start} 至 ${r.end} · 已训练 ${t.count} 次 / ${t.minutes} 分钟 · 记餐 ${r.meal_days} 天 · 提醒 ${r.alert_days} 天</p>
    <small>有完整热量的 ${r.known_days} 天，已录餐食日均 ${r.avg_intake??"—"} kcal。可能未覆盖全天。</small></section>
    <div class="grid"><section><h2>分时段测量</h2>
      ${r.stats.map(s=>line(s.context+" · "+s.name,s.count+" 次 · 均值 "+s.avg+" "+s.unit)+
        "<small>最近日均 "+esc(s.trend.slice(-7).join(" → "))+"</small>").join("")||empty("该时段暂无测量")}
      <h2>晚餐碳水与次日空腹血糖</h2>
      ${p.count} 对记录 · ${p.split==null?"每组需至少 3 对":`按 ${p.split} g 分组，不超过该值 ${p.low_n} 次，均值 ${p.lower}，较高组 ${p.high_n} 次，均值 ${p.upper} mmol/L。仅展示相关性。`}
      <h2>已确认报告对比</h2>
      ${r.reports?esc((r.reports.prior||"暂无上次")+" → "+r.reports.date)+r.reports.items.map(x=>line(x.name,(x.previous??"—")+" → "+x.value+" "+x.unit+"　变化 "+(x.delta??"—"))).join(""):empty("暂无已确认报告")}
    </section><section><h2>同器械训练对比</h2>
      <p>${esc(t.groups.map(x=>x.name+" "+x.sets+" 组").join(" · "))}</p>
      ${t.records.map(x=>line(x.name+" "+x.equipment,x.volume+" kg · 变化 "+(x.change??"—")+"% · 最佳容量 "+x.best+" kg"+(x.strength?" · 估计单次最大力量 "+(x.strength.epley??"—")+" "+x.strength.unit+" · 每组目标 "+x.strength.target+" 次，达标 "+x.strength.reached+"/"+x.strength.working_sets+" 组，最少余力 "+(x.strength.min_rir??"—")+" 次。"+x.strength.hint:""))).join("")||empty("还没有训练记录")}
      <h2>身体变化</h2>
      ${line("体重 / BMI",(b.weight??"—")+" kg / "+(b.bmi??"—"))}
      ${b.eta?line("按近期速度推算达标日期",b.eta+"（仅供参考）"):""}
      ${line("每周训练目标",(b.settings?.weekly??"—")+" 次")}
      ${line("每日蛋白质目标",(b.settings?.protein??"—")+" g")}
      ${line("两周均重差",(b.weekly_change??"—")+" kg")}
      ${line("静息 / 全天（已含运动）",(b.rest??"—")+" / "+(b.tdee??"—")+" kcal")}
      <small>两周各需 3 天体重数据。全天估算需今天的个人档案与活动系数。</small>
      <form id="reviewMetrics" data-days="${days}" data-day="${esc(day)}"><div class="fields">
      ${Object.entries(fields).map(([key,label])=>input(key,label,values[key]??"","type=number step=0.01 min=1")).join("")}
      </div>${submit("保存所选日数据")}</form>
      <form id="reviewPhoto" data-days="${days}" data-day="${esc(day)}"><label>身体变化照片<input type="file" name="file" accept="image/*" required></label>${submit("上传或替换照片")}</form>
      ${b.details.map(x=>line(x.date,Object.entries(x.metrics).map(([k,v])=>fields[k]+" "+v).join(" · "))+(x.photo?btn("photoView","查看照片",x.date)+btn("photoDelete","删除照片",x.date):"")).join("")}
      <img id="photoView" alt="" style="max-width:100%"></section></div>`)
}
async function showRecipes(){
  const r=await api("/nutrition/templates?date="+($("#date")?.value||today()))
  const root=$("#recipes")
  root.replaceChildren()
  for(const rec of [...r.templates,...r.recent]){
    const b=document.createElement("button")
    b.type="button"
    b.textContent=(rec.name||rec.date+" "+rec.meal_name)+" · "+rec.foods.map(f=>f.name).join("、")
    b.onclick=()=>{if(foodEditor.allowDiscard())$("#meal").useDraft(rec)}
    root.appendChild(b)
    if(rec.name)root.insertAdjacentHTML("beforeend",btn("dropRecipe","移除收藏",rec.id))
  }
  if(!root.children.length)root.textContent="暂无可复用的餐食"
}
