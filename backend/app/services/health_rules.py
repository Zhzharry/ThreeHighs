"""Record review signals, without inferring a diagnosis from an isolated reading."""

from collections import defaultdict
from statistics import median


def vital_signals(values):
    """Share the project's existing diary rules. Never count demonstration fields."""

    def value(field):
        return (
            float(values.get(field) or 0)
            if field not in (values.get("demo_fields") or [])
            else 0
        )

    sbp, dbp = value("systolic_pressure"), value("diastolic_pressure")
    glucose = value("fasting_glucose")
    rules = {"pressure": None, "glucose": None}
    if sbp >= 130 or dbp >= 85:
        text = f"血压 {int(sbp) or '—'}/{int(dbp) or '—'} mmHg"
        rules["pressure"] = {
            "title": "血压偏高" if sbp >= 140 or dbp >= 90 else "血压需要关注",
            "risk_level": "high" if sbp >= 160 or dbp >= 100 else "medium",
            "content": text,
            "description": text + "，请核对测量条件和读数。",
        }
    if glucose >= 6.1:
        text = f"空腹血糖 {glucose:g} mmol/L"
        rules["glucose"] = {
            "title": "空腹血糖偏高",
            "risk_level": "high" if glucose >= 7 else "medium",
            "content": text,
            "description": text + "，请核对空腹状态及单位。",
        }
    return rules


def risk(values):
    levels = [s["risk_level"] for s in vital_signals(values).values() if s]
    return "high" if "high" in levels else "medium" if levels else "low"


def deviations(rows):
    """Prior days only. Do not pool fasting/post-meal or different measurement contexts."""
    labels = {
        "systolic_pressure": "收缩压",
        "diastolic_pressure": "舒张压",
        "glucose": "血糖",
        "tc": "总胆固醇",
        "tg": "甘油三酯",
        "ldl": "LDL-C",
        "hdl": "HDL-C",
    }
    history = defaultdict(list)
    grouped = defaultdict(list)
    for row in rows:
        grouped[row["date"]].append(row)
    for day in sorted(grouped):
        observations = defaultdict(list)
        for row in grouped[day]:
            for key, label in labels.items():
                if row[key] is None:
                    continue
                group = (key, row["context"], row["source"] == "report")
                value = float(row[key])
                observations[group].append(value)
                previous = history[group][-28:]
                if len(previous) < 7:
                    continue
                center = median(previous)
                mad = median(abs(v - center) for v in previous)
                # Stable, rounded measurements often have MAD=0. Require a
                # proportional change too so rounding alone cannot fire a flag.
                delta = value - center
                if center > 0 and abs(delta) > max(
                    3.5 * 1.4826 * mad, abs(center) * 0.15
                ):
                    direction = "高" if delta > 0 else "低"
                    row["flags"].append(
                        f"{label}比此前{len(previous)}天同场景中位数{direction} {abs(delta / center):.0%}，请核对"
                    )
        for group, values in observations.items():
            history[group].append(median(values))
