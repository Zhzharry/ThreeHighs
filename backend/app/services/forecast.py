"""Read-only daily measurements and per-indicator rolling-origin forecasts."""

from collections import defaultdict
from datetime import date, datetime, timedelta
from math import fsum

from sqlalchemy import inspect

from app.extensions import db
from app.models import DailyRecord, HealthReading, User, VitalRecord


# Same input limits as DailyVitalsResource. These are not risk thresholds.
LIMITS = {
    "systolic_pressure": (60, 260),
    "diastolic_pressure": (30, 160),
    "fasting_glucose": (1, 40),
    "postprandial_glucose": (1, 40),
}
RANGES = {"7d": 7, "30d": 30, "90d": 90}
HALF_LIFE = 4
MAX_AGE = 3
METHODS = ("ewma", "last", "damped_trend", "weekday")
DAMPING = 0.90
GLUCOSE_CONTEXTS = {"fasting": "fasting_glucose", "postmeal": "postprandial_glucose"}


class InvalidWindow(ValueError):
    pass


def _parse_day(value):
    try:
        day = date.fromisoformat(value)
        if day.isoformat() == value and day.year >= 1000:
            return day
    except (ValueError, TypeError):
        pass
    raise InvalidWindow("日期必须为有效的 YYYY-MM-DD")


def _window(today, range_value, start_date, end_date):
    if range_value not in RANGES:
        raise InvalidWindow("range 仅支持 7d、30d、90d")
    end = today if end_date is None else _parse_day(end_date)
    start = (
        end - timedelta(days=RANGES[range_value] - 1)
        if start_date is None
        else _parse_day(start_date)
    )
    if start > end or end > today or start.year < 1000 or (end - start).days >= 90:
        raise InvalidWindow("区间须按日期先后排列，最多 90 天，不能包含未来日期")
    return start, end


def _legacy_defaults(vital, day, seeds):
    """Bootstrap copied measured_at to created_at. Match IDs and clock, not values alone."""
    seed = seeds.get(vital.daily_record_id) if vital.user_id == 1 else None
    if not seed or seed.get("id") != vital.id or vital.created_at.date() != day:
        return {}
    try:
        seed_time = datetime.fromisoformat(seed.get("measured_at")).time()
    except (TypeError, ValueError):
        return {}
    return seed if vital.created_at.time() == seed_time else {}


def _valid(field, value):
    low, high = LIMITS[field]
    return (
        value is not None
        and not isinstance(value, bool)
        and low <= float(value) <= high
    )


def daily_measurements(user_id, start, end, seeds):
    """Keep different measurement times, suppress exact copies and diary echoes."""
    values = defaultdict(list)
    # Older installations can have the diary schema alone. Inspect this transaction.
    if inspect(db.session.connection()).has_table(HealthReading.__tablename__):
        h = HealthReading
        readings = (
            db.session.query(
                h.reading_date,
                h.reading_time,
                h.context,
                h.systolic_pressure,
                h.diastolic_pressure,
                h.glucose,
            )
            .filter(h.user_id == user_id, h.reading_date.between(start, end))
            .distinct()
        )
        for day, _, context, systolic, diastolic, glucose in readings:
            for field, value in (
                ("systolic_pressure", systolic),
                ("diastolic_pressure", diastolic),
                (GLUCOSE_CONTEXTS.get(context), glucose),
            ):
                if field and _valid(field, value):
                    values[day, field].append(float(value))

    rows = (
        db.session.query(DailyRecord.record_date, VitalRecord)
        .join(VitalRecord, VitalRecord.daily_record_id == DailyRecord.id)
        .filter(
            DailyRecord.user_id == user_id,
            VitalRecord.user_id == user_id,
            DailyRecord.record_date.between(start, end),
        )
    )
    for day, vital in rows:
        if vital.measured_at and vital.measured_at.date() != day:
            continue
        defaults = (
            _legacy_defaults(vital, day, seeds) if vital.demo_fields is None else {}
        )
        if defaults and db.session.get(User, user_id).openid != "demo-openid":
            defaults = {}
        for field in LIMITS:
            value = getattr(vital, field)
            if field in (vital.demo_fields or []) or not _valid(field, value):
                continue
            value = float(value)
            # A diary timestamp belongs to the whole row, not each measurement.
            if value != defaults.get(field) and value not in values[day, field]:
                values[day, field].append(value)
    return values


def vital_trends(user_id, today, range_value, start_date, end_date, seeds):
    start, end = _window(today, range_value, start_date, end_date)
    values = daily_measurements(user_id, start, end, seeds)
    points = []
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        point = {"date": day.isoformat(), **dict.fromkeys(LIMITS)}
        for field in LIMITS:
            readings = values.get((day, field))
            if readings:
                average = round(fsum(readings) / len(readings), 3)
                point[field] = int(average) if average.is_integer() else average
        points.append(point)
    return {
        "range": range_value if start_date is None else "custom",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "sample_counts": {
            field: sum(p[field] is not None for p in points) for field in LIMITS
        },
        "points": points,
    }


def _fit(samples):
    """Fit all candidates to an ordered prefix of (calendar ordinal, value)."""
    last_day, last = samples[-1]
    weights = [2 ** ((day - last_day) / HALF_LIFE) for day, _ in samples]
    level = sum(w * y for w, (_, y) in zip(weights, samples)) / sum(weights)

    # Least squares on actual elapsed days. Center at the last observation.
    recent = samples[-14:]
    n = len(recent)
    x_bar = sum(day - last_day for day, _ in recent) / n
    y_bar = sum(y for _, y in recent) / n
    covariance = variance = 0.0
    for day, y in recent:
        dx = day - last_day - x_bar
        covariance += dx * (y - y_bar)
        variance += dx * dx
    slope = covariance / variance
    intercept = y_bar - slope * x_bar

    weekdays = defaultdict(list)
    for day, y in samples:
        weekdays[day % 7].append(y)
    weekly = {k: sum(v) / len(v) for k, v in weekdays.items() if len(v) >= 2}

    def predict(day):
        # Sum of a finite geometric series: the incremental trend decays each day.
        steps = (1 - DAMPING ** (day - last_day)) / (1 - DAMPING)
        return level, last, intercept + slope * steps, weekly.get(day % 7, level)

    return predict


def _select(samples, days, bounds):
    """Expanding-window MAE. Train strictly before every validation target."""
    errors = [0.0] * len(METHODS)
    low, high = bounds
    count = 0
    # Use at most 12 recent origins. Always score the next real observation,
    # then any further observations within the first requested week.
    first = max(5, len(samples) - 12)
    for stop in range(first, len(samples)):
        predict = _fit(samples[:stop])
        cutoff = samples[stop - 1][0] + min(days, 7)
        for day, actual in samples[stop:]:
            if day > cutoff and day != samples[stop][0]:
                break
            for i, value in enumerate(predict(day)):
                errors[i] += abs(actual - min(high, max(low, value)))
            count += 1
    best = min(range(len(errors)), key=errors.__getitem__)
    # A few validation pairs or a marginal gain do not displace the old baseline.
    if len(samples) - first < 4 or errors[best] >= 0.95 * errors[0]:
        best = 0
    return best, round(errors[best] / count, 4)


def _history(points, today):
    """Collapse duplicate replay rows field by field, independent of row order."""
    by_day = defaultdict(set)
    for point in points:
        day = date.fromisoformat(point["date"])
        if not 0 <= (today - day).days < 30:
            continue
        for field in LIMITS:
            value = point.get(field)
            if _valid(field, value):
                by_day[field, day.toordinal()].add(float(value))
    series = defaultdict(list)
    for (field, day), values in sorted(by_day.items()):
        series[field].append((day, fsum(values) / len(values)))
    return series


def forecast(points, today, days):
    """Replay and production share the same 30-day, per-indicator eligibility rules."""
    if type(days) is not int or not 1 <= days <= 30:
        raise InvalidWindow("days 必须为 1 至 30 的整数")
    series = _history(points, today)
    required = max(7, days)
    metrics = {}
    predictions = [
        {
            "date": (today + timedelta(days=i)).isoformat(),
            **dict.fromkeys(LIMITS),
            "risk_level": None,
        }
        for i in range(1, days + 1)
    ]
    available = 0
    for field, bounds in LIMITS.items():
        samples = series[field]
        last = date.fromordinal(samples[-1][0]) if samples else None
        method = mae = None
        if len(samples) < required:
            status = "insufficient_data"
        elif (today - last).days > MAX_AGE:
            status = "stale"
        else:
            status = "ok"
            available += 1
            index, mae = _select(samples, days, bounds)
            method = METHODS[index]
            predict = _fit(samples)
            low, high = bounds
            for i, row in enumerate(predictions, 1):
                value = min(high, max(low, predict(today.toordinal() + i)[index]))
                row[field] = (
                    round(value, 1) if field.endswith("glucose") else round(value)
                )
        metrics[field] = {
            "status": status,
            "sample_count": len(samples),
            "last_date": last.isoformat() if last else None,
            "method": method,
            "validation_mae": mae,
        }

    if not available:
        status = "insufficient_data"
        explanation = f"暂无可预测指标。每项近30天需至少{required}天有效测量，最近一次距今不超过{MAX_AGE}天。"
    else:
        status = "ok" if available == len(LIMITS) else "partial"
        explanation = (
            "近30天的日记和独立测量去重后按日取均值，空腹和餐后血糖分开计算。"
            "各项按历史滚动验证误差选择加权均值、最近值、阻尼趋势或同星期均值。"
            "缺测过多或过久的指标留空。仅供参考，不能替代实测。"
        )
    return {
        "model_name": "AdaptiveVitalForecast",
        "model_version": "1.3",
        "days": days,
        "as_of": today.isoformat(),
        "status": status,
        "min_samples": required,
        "metrics": metrics,
        "predictions": predictions if available else [],
        "explanation": explanation,
    }
