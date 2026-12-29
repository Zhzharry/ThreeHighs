"""Opt-in next-day comparison. Each forecast origin has a strictly earlier training set."""

from collections import defaultdict
from datetime import date, timedelta
from itertools import pairwise
from statistics import mean
from threading import BoundedSemaphore

from flask import current_app, request
from flask_restful import Resource

from app.api.common.identity import current_user_id
from app.api.common.responses import fail, success
from app.api.fitness.resources import nutrition, today
from app.models import DailyRecord, MealRecord, Workout
from app.services.demo_store import store
from app.services.forecast import LIMITS, _fit, _select

_busy = BoundedSemaphore(1)
LABELS = [
    "上次测量",
    "近三次均值",
    "近七次均值",
    "距上次测量天数",
    "目标日星期",
    "前一天碳水记录",
    "前一天运动分钟",
    "前一天盐分记录",
]
WINDOW = 6
MIN_PAIRS = 24


def context(uid, end):
    start = end - timedelta(days=89)
    meals = defaultdict(list)
    for stamp, row in (
        MealRecord.query.with_entities(DailyRecord.record_date, MealRecord)
        .join(DailyRecord, DailyRecord.id == MealRecord.daily_record_id)
        .filter(
            DailyRecord.user_id == uid,
            MealRecord.user_id == uid,
            DailyRecord.record_date.between(start, end),
        )
    ):
        meals[stamp.toordinal()].append(row)
    exercise = defaultdict(int)
    for row in Workout.query.filter(
        Workout.user_id == uid, Workout.record_date.between(start, end)
    ):
        exercise[row.record_date.toordinal()] += row.duration_min
    return {d: nutrition(rows) for d, rows in meals.items()}, exercise


def features(history, target, meals, exercise):
    prior = meals.get(target - 1, {})
    return [
        history[-1][1],
        mean(x[1] for x in history[-3:]),
        mean(x[1] for x in history[-7:]),
        target - history[-1][0],
        date.fromordinal(target).weekday(),
        prior.get("carbs_g"),
        exercise.get(target - 1),
        prior.get("salt"),
    ]


def glucose_errors(actual, predicted):
    # Port of GluPredKit metrics/rmse.py and mae.py (MIT). Both arrays already
    # use mmol/L. Never apply its optional mg/dL conversion a second time.
    import numpy as np

    if not actual or len(actual) != len(predicted):
        raise ValueError("评测需要等长的实际值和预测值")
    delta = np.asarray(actual) - np.asarray(predicted)
    return {
        "rmse": round(float(np.sqrt(np.nanmean(np.square(delta)))), 3),
        "mae": round(float(np.nanmean(np.abs(delta))), 3),
    }


def compare(samples, field, end, meals, exercise):
    import numpy as np
    import shap
    from xgboost import XGBRegressor

    # Only adjacent days can supply labels for tomorrow. Never fill a missing day with zero.
    indices = [
        i for i in range(7, len(samples)) if samples[i][0] - samples[i - 1][0] == 1
    ]
    low, high = LIMITS[field]

    def estimate(x):
        return min(high, max(low, float(x)))

    x = np.array(
        [features(samples[:i], samples[i][0], meals, exercise) for i in indices]
        + [features(samples, end.toordinal() + 1, meals, exercise)],
        dtype=np.float32,
    )
    y = [samples[i][1] for i in indices]

    def fit(n):
        return XGBRegressor(
            n_estimators=32,
            max_depth=2,
            learning_rate=0.1,
            min_child_weight=2,
            n_jobs=1,
            random_state=42,
            tree_method="hist",
        ).fit(x[:n], y[:n])

    def baseline(prefix, target):
        recent = [p for p in prefix if target - 30 <= p[0] < target]
        method, _ = _select(recent, 1, (low, high))
        return estimate(_fit(recent)(target)[method])

    trial, control = [], []
    for i in range(len(y) - WINDOW, len(y)):
        trial.append(estimate(fit(i).predict(x[i : i + 1])[0]))
        j = indices[i]
        control.append(baseline(samples[:j], samples[j][0]))
    actual = y[-WINDOW:]
    mae = mean(abs(v - a) for v, a in zip(trial, actual))
    ref = mean(abs(v - a) for v, a in zip(control, actual))
    trained = fit(len(y))
    raw = float(trained.predict(x[-1:])[0])
    exp = shap.TreeExplainer(trained)(x[-1:])
    contributions = exp.values[0]
    base = float(exp.base_values[0])
    if not np.isclose(base + sum(contributions), raw, atol=1e-4):
        raise ValueError("特征贡献校验失败")
    effects = [
        {
            "name": LABELS[k],
            "delta": round(float(contributions[k]), 3),
            "missing": bool(np.isnan(x[-1, k])),
        }
        for k in np.argsort(-abs(contributions))
        if abs(contributions[k]) >= 0.0005
    ]
    return {
        "status": "ok",
        "pairs": len(indices),
        "validation_count": WINDOW,
        "tree": round(estimate(raw), 2),
        "baseline": round(baseline(samples, end.toordinal() + 1), 2),
        "preferred": "XGBoost" if mae < ref * 0.95 else "原趋势模型",
        "tree_mae": round(mae, 3),
        "baseline_mae": round(ref, 3),
        "base": round(base, 3),
        "effects": effects,
        "glucose": glucose_errors(actual, trial) if field.endswith("glucose") else None,
    }


class CompareResource(Resource):
    def get(self):
        field = request.args.get("field", "fasting_glucose")
        if field not in LIMITS:
            return fail("请选择血压或血糖指标")
        end = today()
        uid = current_user_id()
        points = store.trends("90d", uid)["points"]
        samples = [
            (date.fromisoformat(p["date"]).toordinal(), p[field])
            for p in points
            if p[field] is not None
        ]
        count = sum(b[0] - a[0] == 1 for a, b in pairwise(samples[6:]))
        if (
            not samples
            or samples[-1][0] != end.toordinal()
            or count < MIN_PAIRS
            or sum(d > end.toordinal() - 23 for d, _ in samples) < 13
        ):
            return success(
                {
                    "status": "insufficient",
                    "pairs": count,
                    "required": MIN_PAIRS,
                    "reason": "需今天有实测、近 23 天至少 13 天有记录，且近 90 天在前 7 个有效日后至少有 24 对相邻日测量。",
                }
            )
        if not _busy.acquire(blocking=False):
            return fail("正在计算，请稍后重试", 50301, 503)
        try:
            result = compare(samples, field, end, *context(uid, end))
            return success(
                dict(result, field=field, date=(end + timedelta(days=1)).isoformat())
            )
        except Exception as exc:  # noqa: BLE001 - isolate optional native engines
            current_app.logger.warning(
                "Forecast comparison unavailable (%s)", type(exc).__name__
            )
            return fail("暂时无法比较模型，原趋势预测仍可使用", 50302, 503)
        finally:
            _busy.release()
