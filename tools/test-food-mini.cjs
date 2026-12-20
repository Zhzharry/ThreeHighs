const assert = require("node:assert/strict")
const fs = require("node:fs")
const dir = __dirname + "/../frontend/miniprogram/pages/daily/"
const editor = require(dir + "meal.js")
const source = fs.readFileSync(dir + "index.js", "utf8")
const template = fs.readFileSync(dir + "index.wxml", "utf8")
const fields = ["calories", "carbs_g", "protein_g", "fiber_g", "fat", "sugar", "salt"]
const candidate = {
  food_id: "rice-1", name: "白米饭", source: "模拟库",
  per100: { calories: 120, carbs_g: 26, protein_g: 2.5, fiber_g: 0.3, fat: 0.3, sugar: 0, salt: 0.01 },
  portions: { 碗: 150 }
}
const estimate = {
  status: "matched", method: "exact", label: "白米饭", source: "模拟库",
  grams: 150, portion_note: "一碗约150克", filled: fields, missing: [], message: "仅供参考"
}
const rice = { name: "米饭", amount: "一碗", food_id: "rice-1", calories: 180, carbs_g: 39,
  protein_g: 3.75, fiber_g: 0.45, fat: 0.45, sugar: 0, salt: 0.015, estimate }
const ambiguous = { ...rice, name: "米", estimate: { ...estimate, status: "ambiguous", method: "fuzzy" } }
const response = (food, candidates = []) => ({ code: 0, data: { food, candidates } })
const event = (dataset, value) => ({ currentTarget: { dataset }, detail: { value } })
const flush = () => new Promise(setImmediate)

// No wx.request, login, storage or server. Drive each timer and response independently.
function setup(meals = []) {
  const timers = new Map(), calls = [], saved = [], messages = []
  let serial = 0
  const timer = (callback, ms) => {
    timers.set(++serial, { callback, ms })
    return serial
  }
  function tick() {
    for (const [key, task] of [...timers]) {
      timers.delete(key)
      task.callback()
    }
  }
  const api = {
    request: (path, options) => new Promise((resolve, reject) => calls.push({ path, ...options, resolve, reject })),
    getMeals: async () => ({ code: 0, data: { meals } }),
    addMeal: async (recordId, data) => { saved.push({ recordId, data }); return { code: 0 } },
    updateMeal: async (id, data) => { saved.push({ id, data }); return { code: 0 } }
  }
  const wx = {
    showToast: ({ title }) => messages.push(title),
    showModal: ({ success }) => success({ confirm: true })
  }
  let page
  const mock = name => {
    if (name === "./meal") return editor
    if (name === "../../services/api") return api
    if (name === "../../ec-canvas/echarts") return {}
    throw new Error("Unexpected module " + name)
  }
  Function("require", "wx", "Page", "setTimeout", "clearTimeout", source)(
    mock, wx, p => { page = p }, timer, key => timers.delete(key))
  page.setData = function (patch, cb) {
    for (const [path, value] of Object.entries(patch)) {
      const parts = path.replace(/\[(\d+)\]/g, ".$1").split(".")
      const key = parts.pop()
      parts.reduce((obj, prop) => obj[prop], this.data)[key] = structuredClone(value)
    }
    cb?.()
  }
  page.data.currentRecordId = 41
  const row = (i = 0) => page.data.mealForm.foods[i]
  const input = (field, value, i) => page.editMealField(event({ uid: row(i).uid, field }, value))
  const manual = (value, i) => page.toggleFoodManual(event({ uid: row(i).uid }, value))
  return { page, api, timers, calls, saved, messages, tick, row, input, manual }
}

async function testResolve() {
  const { page, calls, saved, timers, tick, row, input, manual } = setup()
  page.toggleMealForm()
  page.chooseMealType({ detail: { value: "1" } })
  input("name", " 米")
  input("name", " 米饭 ")
  assert.equal(calls.length, 0)
  assert.equal(timers.size, 1)
  assert.ok([...timers.values()][0].ms > 0)
  tick()
  assert.equal(calls[0].path, "/nutrition/resolve")
  assert.equal(calls[0].method, "POST")
  assert.deepEqual(calls[0].data, { name: "米饭", amount: "" })
  calls[0].resolve(response({ ...rice, estimate: { ...estimate, status: "need_amount" } }))
  await flush()
  assert.deepEqual(row().result.auto, {})
  assert.match(row().result.title, /份量/)
  input("amount", "一碗")
  tick()
  calls[1].resolve(response(rice))
  await flush()
  assert.equal(row().result.auto.calories, "180")
  assert.equal(row().result.auto.sugar, "0")
  assert.match(row().result.detail, /模拟库.*150 g.*一碗/)
  input("calories", "123")
  input("sugar", "0")
  input("amount", "两碗")
  assert.equal(row().result, null)
  tick()
  assert.deepEqual(calls[2].data, { name: "米饭", amount: "两碗", calories: 123, sugar: 0 })
  input("fat", "1.2")
  calls[2].resolve(response({ ...rice, estimate: { ...estimate, method: "alias", filled: ["salt", "fat"] } }))
  await flush()
  assert.equal(row().manual.fat, "1.2")
  input("calories", "")
  tick()
  assert.ok(!("calories" in calls[3].data))
  calls[3].resolve(response({ ...rice, calories: 360 }))
  await flush()
  assert.equal(row().result.auto.calories, "360")
  page.addFood()
  manual(true, 1)
  input("name", "自制汤", 1)
  fields.forEach((key, i) => input(key, String(i), 1))
  tick()
  assert.equal(calls.length, 4)
  await Promise.all([page.saveMeal(), page.saveMeal()])
  assert.deepEqual(saved, [{ recordId: 41, data: { meal_type: "lunch", meal_name: "午餐", foods: [
    { name: "米饭", amount: "两碗", fat: 1.2, sugar: 0 },
    { name: "自制汤", amount: "", manual_only: true, calories: 0, carbs_g: 1, protein_g: 2,
      fiber_g: 3, fat: 4, sugar: 5, salt: 6 }
  ] } }])
  assert.equal(page.data.showMealForm, false)
  console.log("PASS debounce, no default portion, editable estimates, full manual mode and clean multi-food POST")
}

async function testChoice() {
  const { page, calls, saved, tick, row, input } = setup()
  page.toggleMealForm()
  input("name", "米")
  input("amount", "一碗")
  tick()
  calls[0].resolve(response(ambiguous, [candidate]))
  await flush()
  assert.deepEqual(row().result.auto, {})
  assert.equal(row().foodId, "")
  assert.match(row().result.options[0].note, /120 kcal.*150 g/)
  page.selectFood(event({ uid: row().uid, id: "unknown" }))
  tick()
  assert.equal(calls.length, 1)
  page.selectFood(event({ uid: row().uid, id: candidate.food_id }))
  tick()
  assert.deepEqual(calls[1].data, { name: "米", amount: "一碗", food_id: "rice-1" })
  calls[1].resolve(response({ ...rice, estimate: { ...estimate, method: "selected" } }))
  await flush()
  assert.equal(row().result.auto.calories, "180")
  page.clearFoodSelection(event({ uid: row().uid }))
  assert.equal(row().result, null)
  tick()
  assert.deepEqual(calls[2].data, { name: "米", amount: "一碗" })
  calls[2].resolve(response(ambiguous, [candidate]))
  await flush()
  page.selectFood(event({ uid: row().uid, id: candidate.food_id }))
  input("amount", "100g")
  tick()
  assert.equal(calls[3].data.food_id, "rice-1")
  input("name", "豆")
  assert.equal(row().foodId, "")
  assert.equal(row().result, null)
  calls[3].resolve(response(rice))
  await flush()
  assert.equal(row().result, null)
  tick()
  calls[4].resolve(response(ambiguous, [candidate]))
  await flush()
  await page.saveMeal()
  assert.deepEqual(saved[0].data.foods, [{ name: "豆", amount: "100g" }])
  console.log("PASS fuzzy candidate requires selection, recalculation with ID, rename and unconfirmed save")
}

async function testEdit() {
  const meal = { id: 7, meal_name: "晚餐", meal_type: "dinner", foods: [
    { ...rice, sugar: 0, estimate: { ...estimate, method: "selected", filled: fields.filter(k => k !== "sugar") } },
    { name: "汤", fat: 0, estimate: { status: "manual", method: "manual", filled: [] } },
    { name: "旧记录", protein_g: "1.5", salt: 0 }
  ] }
  const { page, calls, saved, tick, row, input } = setup([meal])
  await page.loadMeals(41)
  const { meals, nutrition, macros } = page.data.records
  assert.equal(meals[0].history.length, 3)
  assert.match(meals[0].history[0].note, /模拟库.*估算项.*碳水化合物/)
  assert.equal(meals[0].history[1].badge, "手动")
  assert.equal(meals[0].totals.length, 7)
  assert.equal(nutrition[0].estimated, true)
  assert.equal(nutrition[1].estimated, false)
  assert.deepEqual(macros.map(n => n.value), ["已知小计 39 g", "已知小计 5.25 g", "已知小计 0.45 g"])
  page.editMeal(event({ id: 7 }))
  assert.equal(row().result.auto.calories, "180")
  assert.equal(row().manual.calories, "")
  assert.equal(row().manual.sugar, "0")
  assert.equal(row(1).manualOnly, true)
  input("amount", "半碗")
  input("name", "蔬菜汤", 1)
  input("fiber_g", "3", 2)
  tick()
  assert.equal(calls.length, 2)
  const expected = [
    { name: "米饭", amount: "半碗", food_id: "rice-1", sugar: 0 },
    { name: "蔬菜汤", amount: "", manual_only: true, fat: 0 },
    { name: "旧记录", amount: "", protein_g: 1.5, salt: 0, fiber_g: 3 }
  ]
  assert.deepEqual(calls[1].data, expected[0])
  await page.saveMeal()
  calls.forEach(c => c.resolve(response(rice)))
  await flush()
  assert.deepEqual(saved, [{ id: 7, data: { meal_type: "dinner", meal_name: "晚餐", foods: expected } }])
  assert.equal(page.data.mealForm.foods.length, 0)
  console.log("PASS seven totals, history, mixed automatic, manual and legacy foods in one PUT")
}

async function testRaces() {
  const { page, calls, api, timers, tick, row, input, manual, messages } = setup()
  page.toggleMealForm()
  await page.saveMeal()
  assert.match(messages.pop(), /名称/)
  input("name", "甲")
  page.addFood()
  input("name", "乙", 1)
  input("amount", "一碗", 1)
  tick()
  page.removeFood(event({ uid: row().uid }))
  calls[1].resolve(response(rice))
  calls[0].reject(new Error("removed"))
  await flush()
  assert.equal(row().name, "乙")
  assert.equal(row().result.auto.calories, "180")
  assert.equal(row().error, "")
  input("amount", "半碗")
  tick()
  input("amount", "一碗")
  tick()
  calls[3].resolve(response(rice))
  calls[2].reject(new Error("stale"))
  await flush()
  assert.equal(row().result.auto.calories, "180")
  assert.equal(row().error, "")
  input("name", "丙")
  tick()
  calls[4].resolve({ code: 503, message: "稍后再试" })
  await flush()
  assert.equal(row().result, null)
  assert.equal(row().error, "稍后再试")
  const retry = () => { page.retryFood(event({ uid: row().uid })); tick() }
  retry()
  calls[5].reject(new Error("网络错误"))
  await flush()
  assert.equal(row().error, "网络错误")
  retry()
  calls[6].resolve(response({ name: "丙", estimate: { status: "unknown", method: "none", filled: [] } }))
  await flush()
  assert.match(row().result.title, /未找到/)
  assert.equal(row().error, "")
  retry()
  manual(true)
  calls[7].resolve(response(rice))
  await flush()
  assert.equal(row().result, null)
  input("salt", "-2")
  await page.saveMeal()
  assert.match(messages.pop(), /非负/)
  input("salt", "0")
  api.addMeal = async () => ({ code: 400, message: "保存出错" })
  await page.saveMeal()
  assert.equal(messages.pop(), "保存出错")
  assert.equal(page.data.savingMeal, false)
  assert.equal(row().manual.salt, "0")
  manual(false)
  tick()
  page.loadDailyRecord = () => {}
  page.applySelectedDate("2024-02-20")
  calls[8].resolve(response(rice))
  await flush()
  assert.equal(page.data.showMealForm, false)
  assert.equal(page.data.mealForm.foods.length, 0)
  page.data.currentRecordId = 42
  page.toggleMealForm()
  input("name", "丁")
  assert.equal(timers.size, 1)
  page.onUnload()
  assert.equal(timers.size, 0)
  console.log("PASS reorder, stale success/failure, manual switch, retry, validation, save failure, date and unload")
}

async function testHistorySafety() {
  const unresolved = { ...ambiguous, salt: 0, estimate: { ...ambiguous.estimate,
    filled: fields.filter(key => key !== "salt") } }
  const { page, api, messages, row, calls, tick } = setup([
    { id: 8, meal_type: "extra", meal_name: "加餐", foods: [unresolved, { ...rice, amount: "" }] }
  ])
  let finish
  const getMeals = api.getMeals
  api.getMeals = () => new Promise(resolve => { finish = resolve })
  const old = page.loadMeals(41)
  api.getMeals = getMeals
  await page.loadMeals(41)
  finish({ code: 0, data: { meals: [] } })
  await old
  const { meals, nutrition, macros } = page.data.records
  assert.equal(meals[0].history[0].badge, "未选定")
  assert.equal(meals[0].history[1].badge, "份量待补")
  assert.equal(nutrition[0].value, "待补")
  assert.equal(nutrition[3].value, "已知小计 0 g")
  assert.ok(macros.every(n => n.value === "待补" && !n.estimated))
  page.editMeal(event({ id: 8 }))
  assert.equal(row().foodId, "")
  assert.equal(row().manual.salt, "0")
  assert.equal(row().manual.calories, "")
  tick()
  assert.deepEqual(calls[0].data, { name: "米", amount: "一碗", salt: 0 })
  page.cancelMealEdit()
  calls[0].resolve(response(ambiguous, [candidate]))
  await flush()
  assert.equal(page.data.mealForm.foods.length, 0)
  api.deleteMeal = async () => { throw new Error("删除出错") }
  page.deleteMeal(event({ id: 8 }))
  await flush()
  assert.equal(messages.pop(), "删除出错")
  assert.equal(page.data.savingMeal, false)
  assert.equal(page.data.records.meals.length, 1)
  console.log("PASS stale history, unconfirmed and missing-portion totals, cancel and failed delete")
}

async function testInconsistentSnapshots() {
  const manual = { name: "旧记录", calories: 0, salt: 0, protein_g: 3 }
  const auto = { ...rice, salt: 0, estimate: { ...estimate, filled: fields.filter(key => key !== "salt") } }
  const inconsistent = [
    { status: "matched", method: "fuzzy" }, { status: "unknown" }, { status: "manual" },
    { status: "matched", method: "none" }, { grams: null }, { grams: 0 }
  ].map(info => ({ ...auto, estimate: { ...auto.estimate, ...info } }))
  const meals = [
    { id: 11, foods: [manual, ...inconsistent] },
    { id: 12, foods: [] },
    { id: 13, foods: [{ ...rice, estimate: { ...estimate, missing: ["calories"] } }] },
    { id: 14, foods: [null, { ...auto, amount: 10, estimate: { ...estimate, filled: "calories" } }] }
  ]
  const snapshot = structuredClone(meals)
  const { page, calls, tick } = setup(meals)
  await page.loadMeals(41)
  tick()
  assert.deepEqual(calls, [], "查询历史不能触发重新估算")
  assert.deepEqual(meals, snapshot)
  const { meals: history, nutrition } = page.data.records
  assert.deepEqual(history[0].firstFood, manual)
  for (const item of history[0].otherFoods) {
    assert.equal(item.salt, 0)
    assert.ok(!("calories" in item))
    assert.deepEqual(item.estimate.filled, [])
  }
  assert.equal(history[0].salt, "0 g")
  assert.equal(history[1].totals.length, 7)
  assert.ok(history[1].totals.every(t => t.value === "待补"))
  assert.equal(history[2].firstFood.calories, undefined)
  assert.equal(history[2].firstFood.carbs_g, rice.carbs_g)
  assert.equal(history[3].calories, "热量待补")
  assert.equal(nutrition[0].value, "已知小计 0 kcal")
  assert.equal(nutrition[0].estimated, false)
  assert.ok(nutrition.every(n => !n.complete && !n.progressStyle && !n.warn))
  console.log("PASS incompatible automatic fields, malformed rows, empty meals and explicit legacy zeros")
}

async function run() {
  const { page } = setup()
  for (const [, handler] of template.matchAll(/(?:bind|catch):?\w+="(\w+)"/g)) {
    assert.equal(typeof page[handler], "function", handler)
  }
  await testResolve()
  await testChoice()
  await testEdit()
  await testRaces()
  await testHistorySafety()
  await testInconsistentSnapshots()
}

run().catch(error => { console.error(error); process.exitCode = 1 })
