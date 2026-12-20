// A preview is disposable. Only manual values belong in a resolve or meal request.
const statusText = {
  matched: "已匹配", ambiguous: "请选择食物", unknown: "未找到匹配",
  need_amount: "请补充份量", manual: "手动记录"
}

function preview(food, candidates, fields, amount) {
  const info = food?.estimate
  if (!info || !statusText[info.status] || !Array.isArray(info.filled) || !Array.isArray(candidates)) {
    throw new Error("未能读取估算结果")
  }
  const uncertain = info.status === "ambiguous" || info.method === "fuzzy"
  const matched = !uncertain && info.status === "matched" && !!amount.trim()
  const auto = {}
  if (matched) {
    for (const { key } of fields) {
      if (info.filled.includes(key) && food[key] != null && food[key] !== "") {
        auto[key] = String(food[key])
      }
    }
  }
  const options = candidates.filter(c => c && c.food_id && c.name).map(c => {
    const portions = Object.keys(c.portions || {}).map(unit => `1${unit}约 ${c.portions[unit]} g`)
    const kcal = c.per100?.calories
    return {
      id: c.food_id, name: c.name, source: c.source || "",
      note: [kcal != null ? `每 100 g ${kcal} kcal` : "", ...portions].filter(Boolean).join(" · ")
    }
  })
  const title = uncertain ? statusText.ambiguous : info.status === "matched" && !matched
    ? statusText.need_amount : statusText[info.status]
  return {
    auto, options, uncertain,
    title: [title, !uncertain && info.label].filter(Boolean).join(" · "),
    detail: [!uncertain && info.source, matched && info.grams != null && `${info.grams} g`,
      matched && info.portion_note].filter(Boolean).join(" · "),
    message: info.message || ""
  }
}

function draft(uid, fields, food = {}) {
  const info = food.estimate
  const manualOnly = food.manual_only === true || info?.status === "manual"
  const amount = food.amount || ""
  const manual = {}
  for (const { key } of fields) {
    manual[key] = food[key] == null || info?.filled?.includes(key) ? "" : String(food[key])
  }
  const result = !manualOnly && Array.isArray(info?.filled) && statusText[info.status]
    ? preview(food, [], fields, amount) : null
  return {
    uid, name: food.name || "", amount, manual, manualOnly,
    foodId: !manualOnly && !result?.uncertain && info?.status !== "unknown" ? food.food_id || "" : "",
    result, pending: false, error: ""
  }
}

function payload(row, fields) {
  const data = { name: row.name.trim(), amount: row.amount.trim() }
  if (!data.name) throw new Error("请填写食物名称")
  if (row.manualOnly) data.manual_only = true
  else if (row.foodId) data.food_id = row.foodId
  for (const { key, label } of fields) {
    const raw = row.manual[key].trim()
    if (!raw) continue
    if (!/^(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?$/i.test(raw) || !Number.isFinite(Number(raw))) {
      throw new Error(`${label}请填非负数字`)
    }
    data[key] = Number(raw)
  }
  return data
}

module.exports = { draft, payload, preview }
