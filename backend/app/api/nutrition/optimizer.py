"""Stigler-style diet LP adapted from api-diet-optimizer (MIT).
Quantize to whole grams using HiGHS integrality. All bounds are user inputs."""

from flask import request
from flask_restful import Resource

from app.api.common.responses import fail, success
from app.services.nutrition import catalogue, resolve, summarize

FOODS = ("169757", "170379", "171077", "173424", "172476", "168482", "171688", "173944")


class OptimizerResource(Resource):
    def get(self):
        return success([{"id": f, "name": catalogue().items[f]["name"]} for f in FOODS])

    def post(self):
        data = request.get_json(silent=True)
        if not isinstance(data, dict):
            return fail("请输入配餐目标")
        ids = data.get("foods")
        if (
            not isinstance(ids, list)
            or not 2 <= len(ids) <= 8
            or not all(isinstance(i, str) and i in FOODS for i in ids)
            or len(set(ids)) != len(ids)
        ):
            return fail("请选择 2 至 8 种不同食物")
        for key, limit in [("calories", 3000), ("protein_g", 300), ("salt", 30)]:
            value = data.get(key)
            if (
                type(value) not in (int, float)
                or not 0 <= value <= limit
                or (key == "calories" and not value)
            ):
                return fail("请核对热量、蛋白质和盐的目标值")
        meal = data.get("meal_type", "lunch")
        if meal not in ("breakfast", "lunch", "dinner", "extra"):
            return fail("餐次无效")
        import numpy as np
        from scipy.optimize import linprog

        foods = [catalogue().items[k] for k in ids]
        kcal, protein, salt = (
            np.array(
                [
                    [f["per100"][k] for f in foods]
                    for k in ("calories", "protein_g", "salt")
                ],
                dtype=float,
            )
            / 100
        )
        if not np.isfinite([kcal, protein, salt]).all():
            return fail("食物资料不完整，请重选")
        # Last variable is absolute energy deviation. Use salt as secondary cost.
        target = data["calories"]
        result = linprog(
            [*salt, 100],
            A_ub=[[*kcal, -1], [*-kcal, -1], [*-protein, 0], [*salt, 0]],
            b_ub=[target, -target, -data["protein_g"], data["salt"]],
            bounds=[(20, 300)] * len(ids) + [(0, target * 0.05)],
            integrality=[1] * len(ids) + [0],
            method="highs",
            options={"time_limit": 2},
        )
        if result.status == 2:
            return fail("这些食材无法同时满足目标，请调整食材或限制。", 42201, 422)
        if not result.success:
            return fail("求解暂未完成，请减少食材后重试", 50303, 503)
        draft = [
            resolve({"food_id": i, "name": f["name"], "amount": f"{round(g)}克"}, [])[
                "food"
            ]
            for i, f, g in zip(ids, foods, result.x)
        ]
        total = summarize(draft)
        if (
            abs(total["calories"] - target) > target * 0.05 + 1e-6
            or total["protein_g"] < data["protein_g"]
            or total["salt"] > data["salt"]
        ):
            return fail("按显示精度换算后不满足限制，请调整目标", 42201, 422)
        return success({"foods": draft, "summary": total, "meal_type": meal})
