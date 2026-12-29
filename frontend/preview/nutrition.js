// Classic script. Shared HTML helpers and the authenticated api() are provided by app.js.
const foodEditor = (() => {
  const types = {breakfast:"早餐", lunch:"午餐", dinner:"晚餐", extra:"加餐"}
  const nutrients = Object.entries({
    calories:"热量", carbs_g:"碳水化合物", protein_g:"蛋白质", fiber_g:"膳食纤维",
    fat:"脂肪", sugar:"总糖", salt:"盐"
  })
  const unit = key => key === "calories" ? "kcal" : "g"
  const known = n => (typeof n === "number" || (typeof n === "string" && n.trim() !== "")) &&
    Number.isFinite(Number(n)) && Number(n) >= 0
  const estimated = (food,key) => Array.isArray(food.estimate?.filled) && food.estimate.filled.includes(key)
  const stops = new WeakMap()
  function dispose(root) {
    for (const row of root.querySelectorAll(".food-row")) stops.get(row)?.()
  }

  function statusOf(e,amount) {
    if (e?.method === "fuzzy") return "ambiguous"
    if (e?.status === "matched" && (typeof amount !== "string" || !amount.trim())) return "need_amount"
    return e?.status
  }

  // Read snapshots only. Keep explicit entries (including zero) even when
  // their accompanying estimate cannot be used. Never mutate the API response.
  function historyFoods(meal) {
    if (!Array.isArray(meal.foods)) return []
    return meal.foods.map(raw => {
      const food = {...raw}
      const e = food.estimate
      const state = food.manual_only ? "manual" : statusOf(e,food.amount)
      const usable = state === "matched" && !["none","manual"].includes(e?.method)
      for (const [key] of nutrients) {
        if (!known(food[key]) || (!usable && estimated(food,key))) delete food[key]
      }
      if (e && !usable) {
        const status = state === "matched" ? "unknown" : state
        food.estimate = {...e,status,filled:[],grams:null,portion_note:"",label:"",source:""}
        if (status !== "need_amount") delete food.food_id
      }
      return food
    })
  }
  const control = (action,label,id = "") =>
    `<button type="button" data-food-action="${action}" data-id="${esc(id)}">${esc(label)}</button>`

  function summary(foods,hasEmptyMeal) {
    return `<dl class="food-summary">${nutrients.map(([key,label]) => {
      const values = foods.map(f => f[key]).filter(known)
      const sum = values.reduce((s,n) => s + Number(n),0)
      const partial = values.length && (hasEmptyMeal || values.length < foods.length)
      const auto = foods.some(f => known(f[key]) && estimated(f,key))
      const total = sum > 0 && sum < 0.0001 ? "&lt;0.0001" : Number(sum.toFixed(4))
      return `<div data-key="${key}"><dt>${label}</dt>
        <dd>${values.length ? total + " " + unit(key) : "待补"}</dd>
        <small>${[partial && "已知小计",auto && "含估算"].filter(Boolean).join(" · ")}</small></div>`
    }).join("")}</dl>`
  }

  function description(e,state) {
    if (!e) return ""
    const status = {matched:"已匹配", ambiguous:"请选择食物", unknown:"未匹配", need_amount:"待补份量", manual:"手动记录"}
    const grams = state === "matched" && known(e.grams) ? e.grams + " g" : ""
    const details = state === "ambiguous" ? [e.message] : [e.label,grams,e.portion_note,e.source,e.message]
    return `<b>${esc(status[state])}</b> ${details.filter(Boolean).map(esc).join(" · ")}`
  }

  function history(meal) {
    return `<article class="meal-history" data-id="${esc(meal.id)}">
      <div class="row"><strong>${esc(meal.meal_name || types[meal.meal_type])}</strong>
      ${btn("favorite","收藏",meal.id)}${control("edit","编辑",meal.id)}${btn("deleteMeal","删除",meal.id,"danger")}</div>
      ${meal.foods.map(f => `<div class="meal-item">
        <b>${esc(f.name)}</b>　${esc(f.amount || "份量未填")}
        <small>${description(f.estimate,statusOf(f.estimate,f.amount))}</small>
        <div>${nutrients.map(([key,label]) =>
          `<span>${label} ${known(f[key]) ? esc(f[key]) + " " + unit(key) + (estimated(f,key) ? "（估算）" : "") : "待补"}</span>`
        ).join("")}</div></div>`).join("") || empty("本餐缺少食物明细，营养值待补。")}</article>`
  }

  function section(recordId,meals) {
    meals = meals.map(meal => ({...meal,foods:historyFoods(meal)}))
    const foods = meals.flatMap(m => m.foods)
    return `<section class="wide" id="nutrition">
      <div class="row"><h2>饮食记录</h2><small>当日已保存 · ${meals.length} 餐 / ${foods.length} 项食物</small></div>
      ${summary(foods,meals.some(m => !m.foods.length))}
      <small>总糖包括食物本身的糖。盐为钠换算的食盐当量。缺项不计入小计。</small>
      <details><summary>目标配餐 · 一句话记餐 · 收藏套餐 · 包装营养表</summary>
        <form id="planMeal"><h3>按营养目标配一餐</h3><small>至少选两种，按住 Ctrl 多选。每种 20 至 300 克，不含另加的油盐。热量允许偏差 5%。</small>
          <label>食材<select name="ingredient" multiple size="8" required>
            <option value="169757">米饭（熟）</option><option value="170379">西兰花（生）</option><option value="171077">鸡胸肉（生）</option><option value="173424">水煮鸡蛋</option><option value="172476">普通豆腐</option><option value="168482">红薯（生）</option><option value="171688">苹果（带皮）</option><option value="173944">香蕉</option>
          </select></label>
          <label>热量目标 kcal<input type="number" required name="calories" min="1"></label>
          <label>最低蛋白质 g<input type="number" required name="protein_g" min="0" step=".1"></label>
          <label>最高食盐 g<input type="number" required name="salt" min="0" step=".01"></label>
          ${submit("生成配餐草稿")}</form>
        <form id="parseMeal"><label>饮食描述<input name="text" required placeholder="早餐两个鸡蛋、150克米饭"></label>${submit("生成草稿")}</form>
        <form id="labelMeal"><label>食用量（与标签同单位，克或毫升）<input type="number" name="serving" min="0.01" max="5000" step="0.01" placeholder="100"></label><label>每100克或100毫升单列标签<input type="file" name="file" required accept="image/*"></label>${submit("识别营养表")}</form>
        <small>识别时按食用量换算。请核对标签单位，之后修改份量时需同步调整手填的营养值。</small>
        ${btn("recipes","复用收藏或最近餐食")}<div id="recipes"></div>
      </details>
      <div id="meal-history">${meals.map(history).join("") || empty("当日暂无饮食记录")}</div>
      <form id="meal" data-id="${esc(recordId)}">
        <div class="row meal-head">
          <label>餐次<select name="meal_type">${options(types)}</select></label>
          ${submit("添加饮食")}<span hidden>${control("cancel","取消编辑")}</span>
        </div>
        <small>名称和份量分开填。输入会发往本项目后端预览，先选完全手动可关闭。留空份量不估算。可直接修改估算值，清空手填值可恢复估算。</small>
        <div class="food-rows"></div>
        ${control("add","＋ 添加食物")}
      </form></section>`
  }

  function candidates(items) {
    return items.map(item => {
      const portions = Object.entries(item.portions || {}).map(([u,g]) => "1" + u + "约 " + g + " g")
      const kcal = item.per100?.calories
      const info = [item.source,known(kcal) && ("每 100 g " + kcal + " kcal"),...portions]
      return `<button type="button" data-name="${esc(item.name)}" data-food-action="select" data-id="${esc(item.food_id)}">
        ${esc(item.name)}<small>${info.filter(Boolean).map(esc).join(" · ")}</small></button>`
    }).join("")
  }

  // Read live controls, including values set without an input event. An explicit
  // edit removes data-auto even if the new number equals the old estimate.
  function payload(row) {
    const fields = row.elements
    const name = fields.namedItem("name").value.trim()
    const food = {name, amount:fields.namedItem("amount").value.trim()}
    if (fields.namedItem("manual_only").checked) food.manual_only = true
    else if (row.dataset.foodId && row.dataset.boundName === name) food.food_id = row.dataset.foodId
    for (const [key] of nutrients) {
      const field = fields.namedItem(key)
      if (field.value !== "" && field.value !== field.dataset.auto) food[key] = Number(field.value)
    }
    return food
  }

  function showValue(field,value,auto) {
    delete field.dataset.auto
    field.value = known(value) ? String(value) : ""
    if (auto && field.value !== "") field.dataset.auto = field.value
    field.nextElementSibling.textContent = field.value === "" ? "" : auto ? "估算" : "手填"
  }

  function addRow(list,food = {}) {
    const row = document.createElement("fieldset")
    row.className = "food-row"
    row.innerHTML = `<div class="row food-head">
        <strong></strong>${check("manual_only","完全手动",food.manual_only ?? food.estimate?.status === "manual")}
        ${control("remove","移除")}
      </div>
      <div class="fields">
        ${input("name","食物名称",food.name,'required maxlength="150" autocomplete="off" placeholder="如 米饭"')}
        ${input("amount","份量",food.amount,'maxlength="128" placeholder="如 一碗、150 g"')}
      </div>
      <div class="row food-picked" hidden></div>
      <div class="food-status" role="status"></div>
      <div class="food-candidates"></div>
      <div class="food-values">${nutrients.map(([key,label]) =>
        `<label>${label} · ${unit(key)}<input type="number" inputmode="decimal" min="0" step="any" name="${key}" placeholder="待补"><small></small></label>`
      ).join("")}</div>`
    list.append(row)
    const field = key => row.elements.namedItem(key)
    const status = row.querySelector(".food-status")
    const picked = row.querySelector(".food-picked")
    const choices = row.querySelector(".food-candidates")
    let timer, request
    function bind(id,label) {
      row.dataset.foodId = id || ""
      row.dataset.boundName = field("name").value.trim()
      picked.hidden = !id
      picked.innerHTML = id ? "已选 · " + esc(label || row.dataset.boundName) + control("unselect","重新匹配") : ""
    }
    const initial = statusOf(food.estimate,food.amount)
    if (!field("manual_only").checked && !["unknown","ambiguous"].includes(initial)) bind(food.food_id)
    for (const [key] of nutrients) showValue(field(key),food[key],estimated(food,key))

    function stop() {
      clearTimeout(timer)
      request?.abort()
    }
    stops.set(row,stop)

    function preview(reason) {
      stop()
      if (reason === "name" || reason === "manual_only") bind("")
      choices.innerHTML = ""
      status.dataset.status = ""
      if (!nutrients.some(([key]) => key === reason)) {
        for (const [key] of nutrients) {
          const el = field(key)
          if (el.dataset.auto === el.value) showValue(el,null,false)
        }
      }
      const body = payload(row)
      if (body.manual_only || !body.name) {
        status.dataset.status = body.manual_only ? "manual" : ""
        status.textContent = body.manual_only ? "完全手动 · 不查询食物库，仅保存填写的数值。" : "输入名称后查询食物库"
        return
      }
      status.textContent = "正在查询食物库…"
      request = new AbortController()
      const {signal} = request
      async function resolve() {
        if (!row.isConnected || signal.aborted) return
        try {
          const {food:result,candidates:items = []} = await api("/nutrition/resolve","POST",body,signal)
          if (!row.isConnected || signal.aborted) return
          const e = result.estimate
          if (!Array.isArray(e?.filled) || !Array.isArray(items)) throw new Error("估算结果格式错误")
          const state = statusOf(e,body.amount)
          if (state === "ambiguous" || state === "unknown") bind("")
          status.dataset.status = state
          status.innerHTML = description(e,state)
          if (state !== "matched") choices.innerHTML = candidates(items)
          for (const [key] of nutrients) {
            const el = field(key)
            if (el.value !== "" && el.value !== el.dataset.auto) continue
            const auto = state === "matched" && estimated(result,key)
            showValue(el,auto ? result[key] : null,auto)
          }
        } catch (error) {
          if (!row.isConnected || signal.aborted) return
          status.dataset.status = "error"
          status.textContent = "预览失败，可继续填写或重试。"
          choices.innerHTML = control("retry","重新预览")
        }
      }
      if (reason === "select" || reason === "retry") resolve()
      else timer = setTimeout(resolve,300)
    }

    row.addEventListener("input",event => {
      const el = event.target
      if (nutrients.some(([k]) => k === el.name)) {
        delete el.dataset.auto
        el.nextElementSibling.textContent = el.value === "" ? "" : "手填"
      }
      preview(el.name)
    })
    choices.addEventListener("click",event => {
      const button = event.target.closest("button")
      if (!button) return
      if (button.dataset.foodAction === "select") bind(button.dataset.id,button.dataset.name)
      preview(button.dataset.foodAction)
    })
    picked.addEventListener("click",event => {
      if (!event.target.closest("button")) return
      bind("")
      preview("retry")
    })
    if (initial === "matched" || initial === "manual") {
      status.dataset.status = initial
      status.innerHTML = description(food.estimate,initial)
    } else preview("init")
    return row
  }

  function allowDiscard() {
    return !document.querySelector("#meal")?.dataset.dirty || confirm("餐食尚未保存，放弃这次修改吗？")
  }

  function mount(form,meals) {
    const dirty = () => { form.dataset.dirty = "1" }
    form.addEventListener?.("input", dirty)
    form.addEventListener?.("change", dirty)
    const list = form.querySelector(".food-rows")
    const cancel = form.querySelector('[data-food-action="cancel"]').parentElement
    function renumber() {
      const add = form.querySelector('[data-food-action="add"]')
      add.disabled = list.children.length >= 50
      add.textContent = "＋ 添加食物（" + list.children.length + "/50）"
      Array.from(list.children).forEach((row,i) => {
        row.querySelector("strong").textContent = "食物 " + (i+1)
        row.querySelector('[data-food-action="remove"]').hidden = list.children.length === 1
      })
    }
    function load(meal) {
      delete form.dataset.dirty
      form.dataset.mealId = meal?.id ?? ""
      form.elements.meal_type.value = meal?.meal_type || "breakfast"
      form.querySelector("button[type=submit]").textContent = meal ? "保存修改" : "添加饮食"
      cancel.hidden = !meal
      dispose(list)
      list.replaceChildren()
      const foods = meal ? historyFoods(meal) : []
      for (const food of foods.length ? foods : [{}]) addRow(list,food)
      renumber()
    }
    form.useDraft=meal=>{
      load({...meal,id:null})
      form.querySelector("button[type=submit]").textContent="确认添加"
      form.dataset.dirty="1"
      form.scrollIntoView({block:"start"})
    }
    load()
    form.closest("#nutrition").addEventListener("click",event => {
      const button = event.target.closest("[data-food-action]")
      if (!button) return
      const {foodAction,id} = button.dataset
      if (["edit","cancel"].includes(foodAction) && !allowDiscard()) return
      if (["remove","add","select","unselect"].includes(foodAction)) dirty()
      switch (foodAction) {
        case "add":
          if (list.children.length >= 50) return
          addRow(list).elements.namedItem("name").focus()
          renumber()
          break
        case "remove": {
          const row = button.closest(".food-row")
          stops.get(row)()
          row.remove()
          renumber()
          break
        }
        case "edit":
          load(meals.find(meal => String(meal.id) === id))
          form.scrollIntoView({block:"start"})
          break
        case "cancel": load(); break
      }
    })
  }

  async function save(form) {
    const {id,mealId} = form.dataset
    const foods = Array.from(form.querySelectorAll(".food-row"),payload)
    if (foods.some(f => !f.name)) throw new Error("请填写每种食物的名称")
    const body = {meal_type:form.elements.meal_type.value,foods}
    if (mealId) return api("/meals/"+mealId,"PUT",body)
    return api(`/daily-records/${id}/meals`,"POST",body)
  }

  return {section,mount,save,dispose,allowDiscard}
})()
