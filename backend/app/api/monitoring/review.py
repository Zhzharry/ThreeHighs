"""Descriptive statistics. One paired observation per date, no causal inference."""

import re
from collections import defaultdict
from datetime import timedelta
from decimal import Decimal
from statistics import mean, median

from app.api.common.identity import current_user_id
from app.api.common.responses import fail, success
from app.api.fitness.resources import Personal, day, nutrition, today
from app.extensions import db
from app.models import (
    DailyRecord,
    HealthAlert,
    HealthReading,
    MealRecord,
    MedicalReport,
    ReportIndicator,
)
from flask import request

from .resources import METRICS, _daily, _manual, _reports

LABELS = dict(
    morning="晨间",
    evening="晚间",
    fasting="空腹",
    postmeal="餐后",
    post1h="餐后1小时",
    post2h="餐后2小时",
    premeal="餐前",
    bedtime="睡前",
    random="随机",
    before_exercise="运动前",
    after_exercise="运动后",
    lab="检验",
    other="其他",
)
NAMES = dict(
    zip(
        METRICS,
        ["收缩压", "舒张压", "脉搏", "血糖", "总胆固醇", "甘油三酯", "LDL-C", "HDL-C"],
    )
)


def comparison(uid, end):
    rows = (
        MedicalReport.query.filter(
            MedicalReport.user_id == uid,
            MedicalReport.report_date <= end,
            MedicalReport.status == "completed",
            MedicalReport.source.notin_(("demo", "sample")),
            db.or_(
                MedicalReport.file_url.is_(None),
                MedicalReport.file_url != "/storage/uploads/demo-report.pdf",
            ),
        )
        .order_by(MedicalReport.report_date.desc(), MedicalReport.id.desc())
        .limit(2)
        .all()
    )
    if not rows:
        return None

    def panel(row):
        cells = defaultdict(list)
        for r in ReportIndicator.query.filter_by(user_id=uid, report_id=row.id):
            cells[(r.indicator_name.strip(), (r.unit or "").strip())].append(r)
        return cells

    latest = panel(rows[0])
    prior = panel(rows[1]) if len(rows) > 1 else {}
    out = []
    for (name, unit), items in latest.items():
        previous = prior.get((name, unit), [])
        for item in items:
            prev = (
                previous[0].value if len(previous) == len(items) == 1 and unit else None
            )
            delta = None
            if prev and all(
                re.fullmatch(r"-?[0-9]+(?:[.][0-9]+)?", x) for x in (item.value, prev)
            ):
                delta = float(Decimal(item.value) - Decimal(prev))
            out.append(
                dict(
                    name=name,
                    unit=unit,
                    value=item.value,
                    previous=prev,
                    delta=delta,
                    status=item.result_status,
                )
            )
    return dict(
        date=rows[0].report_date.isoformat(),
        id=rows[0].id,
        prior=rows[1].report_date.isoformat() if len(rows) > 1 else None,
        items=out,
    )


def paired(dinners, fasting):
    pairs = []
    for stamp, rows in dinners.items():
        values = fasting.get((stamp + timedelta(days=1)).isoformat())
        carbs = nutrition(rows)["carbs_g"]
        if carbs is not None and values:
            pairs.append((carbs, mean(values)))
    n = len(pairs)
    if n < 6:
        return dict(count=n)
    split = median(c for c, _ in pairs)
    lower = [v for c, v in pairs if c <= split]
    upper = [v for c, v in pairs if c > split]
    if min(len(lower), len(upper)) < 3:
        return dict(count=n)
    return dict(
        count=n,
        split=round(split, 3),
        lower=round(mean(lower), 2),
        upper=round(mean(upper), 2),
        low_n=len(lower),
        high_n=len(upper),
    )


def review(uid, end, days):
    start = end - timedelta(days=days - 1)
    raw = HealthReading.query.filter(
        HealthReading.user_id == uid, HealthReading.reading_date.between(start, end)
    )
    entries = (
        [_manual(r) for r in raw]
        + list(_daily(uid, start, end))
        + list(_reports(uid, start, end))
    )
    grouped = defaultdict(list)
    fasting = defaultdict(list)
    for r in entries:
        for key in METRICS:
            if r[key] is None:
                continue
            grouped[r["context"], key].append((r["date"], r[key]))
            if key == "glucose" and r["context"] == "fasting":
                fasting[r["date"]].append(r[key])
    stats = []
    for (context, key), points in sorted(grouped.items()):
        values = [v for _, v in points]
        per_day = defaultdict(list)
        for stamp, v in points:
            per_day[stamp].append(v)
        dates = sorted(per_day)
        trend = [round(mean(per_day[d]), 2) for d in dates]
        stats.append(
            dict(
                context=LABELS.get(context, context),
                key=key,
                name=NAMES[key],
                count=len(values),
                days=len(dates),
                avg=round(mean(values), 2),
                minimum=min(values),
                maximum=max(values),
                unit="mmHg"
                if key.endswith("pressure")
                else "次/分"
                if key == "pulse"
                else "mmol/L",
                first=dates[0],
                last=dates[-1],
                trend=trend,
            )
        )
    meals = (
        db.session.query(DailyRecord.record_date, MealRecord)
        .join(MealRecord, DailyRecord.id == MealRecord.daily_record_id)
        .filter(
            DailyRecord.user_id == uid,
            MealRecord.user_id == uid,
            DailyRecord.record_date.between(start, end),
        )
    )
    dinners = defaultdict(list)
    food = defaultdict(list)
    for stamp, row in meals:
        food[stamp].append(row)
        if row.meal_type == "dinner":
            dinners[stamp].append(row)
    intake = [nutrition(rows)["intake_kcal"] for rows in food.values()]
    known = [x for x in intake if x is not None]
    alerts = {
        d
        for (d,) in db.session.query(HealthAlert.record_date).filter(
            HealthAlert.user_id == uid, HealthAlert.record_date.between(start, end)
        )
    }
    streak = 0
    while end - timedelta(days=streak) in alerts:
        streak += 1
    return dict(
        start=start.isoformat(),
        end=end.isoformat(),
        days=days,
        stats=stats,
        pairs=paired(dinners, fasting),
        reports=comparison(uid, end),
        meal_days=len(food),
        known_days=len(known),
        avg_intake=round(mean(known), 1) if known else None,
        alert_days=len(alerts),
        streak=streak,
    )


class ReviewResource(Personal):
    def get(self):
        days = request.args.get("days", "7")
        if days not in ("7", "30", "90"):
            return fail("请选择7、30或90天")
        return success(
            review(
                current_user_id(),
                day(request.args.get("date", today().isoformat())),
                int(days),
            )
        )
