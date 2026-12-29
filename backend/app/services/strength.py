"""Adapted from fitness-calc and GymCoach (MIT, see docs/third-party)."""

from decimal import ROUND_HALF_UP, Decimal


def strength(items, target):
    mode = items[0]["mode"]
    if mode not in {"single", "total", "per_side"}:
        return None
    sets = [s for ex in items for s in ex["sets"] if s["weight_kg"] > 0]
    if not sets:
        return None
    estimates = []
    for s in sets:
        reps = s["reps"]
        if 1 <= reps <= 10:
            w = Decimal(str(s["weight_kg"]))
            e = w if reps == 1 else w * (30 + reps) / 30
            estimates.append(float(e.quantize(Decimal("0.1"), ROUND_HALF_UP)))
    # GymCoach double progression: drop sets never decide readiness to progress.
    peak = max(s["weight_kg"] for s in sets)
    work = [s for s in sets if s["weight_kg"] == peak]
    reached = sum(s["reps"] >= target for s in work)
    reserves = [round(10 - s["rpe"], 1) for s in work if s.get("rpe") is not None]
    reserve = min(reserves) if len(reserves) == len(work) else None
    if reached < len(work):
        hint = "尚未全部达标，先保持负重。"
    elif reserve is None:
        hint = "次数达标。补齐最高负重组的用力程度后再评估。"
    elif reserve < 2:
        hint = "次数达标，但余力较少，先保持负重。"
    else:
        hint = "次数和余力达标，可与教练讨论下一档负重。"
    return {
        "epley": max(estimates, default=None),
        "unit": "kg/侧" if mode == "per_side" else "kg",
        "peak": peak,
        "working_sets": len(work),
        "reached": reached,
        "target": target,
        "min_rir": reserve,
        "hint": hint,
    }
