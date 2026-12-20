"""Read-only vital history and per-indicator level forecasts."""

from datetime import date, datetime, timedelta

from app.extensions import db
from app.models import DailyRecord, VitalRecord, User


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


def vital_trends(user_id, today, range_value, start_date, end_date, seeds):
    start, end = _window(today, range_value, start_date, end_date)
    rows = (
        db.session.query(DailyRecord.record_date, VitalRecord)
        .join(
            VitalRecord,
            VitalRecord.daily_record_id == DailyRecord.id,
        )
        .filter(
            DailyRecord.user_id == user_id,
            VitalRecord.user_id == user_id,
            DailyRecord.record_date.between(start, end),
            db.or_(
                VitalRecord.measured_at.is_(None), VitalRecord.measured_at < end + timedelta(days=1)
            ),
        )
    )
    points = {}
    for offset in range((end - start).days + 1):
        day = start + timedelta(days=offset)
        points[day] = {"date": day.isoformat(), **dict.fromkeys(LIMITS)}
    for day, vital in rows:
        defaults = _legacy_defaults(vital, day, seeds) if vital.demo_fields is None else {}
        if defaults and db.session.get(User, vital.user_id).openid != "demo-openid":
            defaults = {}
        for field, (low, high) in LIMITS.items():
            value = getattr(vital, field)
            if value is None or not low <= float(value) <= high:
                continue
            value = float(value) if field.endswith("glucose") else int(value)
            if field not in (vital.demo_fields or []) and value != defaults.get(field):
                points[day][field] = value
    return {
        "range": range_value if start_date is None else "custom",
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "sample_counts": {
            field: sum(p[field] is not None for p in points.values()) for field in LIMITS
        },
        "points": list(points.values()),
    }


def _level(samples, field):
    weights = [2 ** (-age / HALF_LIFE) for age, _ in samples]
    mean = sum(w * value for w, (_, value) in zip(weights, samples)) / sum(weights)
    return round(mean, 1) if field.endswith("glucose") else round(mean)


def forecast(points, today, days):
    """Use calendar age, never padded values or earlier predictions, as input."""
    if not 1 <= days <= 30:
        raise InvalidWindow("days 必须为 1 至 30 的整数")
    # Count at most one observation per calendar day, even when replaying history.
    history = {(today - date.fromisoformat(p["date"])).days: p for p in points}
    required = max(7, days)
    values = dict.fromkeys(LIMITS)
    metrics = {}
    for field in LIMITS:
        samples = [
            (age, point[field])
            for age, point in history.items()
            if 0 <= age < 30 and point.get(field) is not None
        ]
        age = min((age for age, _ in samples), default=None)
        if len(samples) < required:
            status = "insufficient_data"
        elif age > MAX_AGE:
            status = "stale"
        else:
            status = "ok"
            values[field] = _level(samples, field)
        metrics[field] = {
            "status": status,
            "sample_count": len(samples),
            "last_date": (today - timedelta(days=age)).isoformat() if age is not None else None,
        }

    available = sum(value is not None for value in values.values())
    if not available:
        status = "insufficient_data"
        explanation = (
            f"暂无可预测指标。每项近30天需至少{required}天有效测量，最近一次距今不超过{MAX_AGE}天。"
        )
    else:
        status = "ok" if available == len(values) else "partial"
        explanation = "按近30天实测值加权估计，近期权重更高。各日沿用同一估计，缺测过多或过久的指标留空。仅供参考，不能替代实测。"
    return {
        "model_name": "ExponentiallyWeightedMean",
        "model_version": "1.0",
        "days": days,
        "as_of": today.isoformat(),
        "status": status,
        "min_samples": required,
        "metrics": metrics,
        "predictions": [
            {"date": (today + timedelta(days=i)).isoformat(), **values, "risk_level": None}
            for i in range(1, days + 1)
        ]
        if available
        else [],
        "explanation": explanation,
    }
