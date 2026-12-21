"""Explain the user's own recorded food portions without inventing clinical targets."""

from collections import defaultdict
from decimal import Decimal, InvalidOperation


def meal_insights(items, summary):
    if not items:
        return []
    names = {
        "calories": "热量",
        "carbs_g": "碳水",
        "protein_g": "蛋白质",
        "fiber_g": "膳食纤维",
        "fat": "脂肪",
        "sugar": "总糖",
        "salt": "食盐当量",
    }
    notes = []
    missing = summary["missing"]
    if missing:
        label = "、".join(names[f] for f in missing)
        notes.append(f"{label}有未填项，请核对份量和包装标签。缺失值不按零计算。")
    grouped = {key: defaultdict(Decimal) for key in ("salt", "carbs_g", "fat", "sugar")}
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "未命名食物").strip()[:32]
        for key, values in grouped.items():
            try:
                grams = Decimal(str(item.get(key)))
                if grams.is_finite() and 0 < grams <= Decimal("999999.99"):
                    values[name] += grams
            except InvalidOperation:
                continue
    for field, values in grouped.items():
        if not values or field in missing:
            continue
        name, grams = max(values.items(), key=lambda entry: (entry[1], entry[0]))
        pct = round(100 * grams / sum(values.values()))
        hint = {
            "salt": "可先核对调味料和份量",
            "carbs_g": "可对照每餐份量",
            "fat": "可核对烹调用油",
            "sugar": "总糖包含食物自带的糖",
        }[field]
        basis = "估算" if field in summary["estimated"] else "记录"
        notes.append(
            f"{names[field]}贡献最多的食物为{name}，{basis}约 {float(grams):g} g，占已记总量的 {pct}%。{hint}。"
        )
    return notes
