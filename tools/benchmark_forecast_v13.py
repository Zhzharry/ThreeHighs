"""Synthetic rolling holdouts with deterministic ground truth. No patient data."""

import sys
from collections import Counter
from datetime import date, timedelta
from pathlib import Path
from random import Random
from statistics import mean

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.forecast import forecast


def run():
    rng = Random(1307)
    for shape in ("flat", "rising", "falling", "weekly", "noise"):
        model, base, chosen = [], [], Counter()
        for n in range(32):
            start = date(2025, 1, 1) + timedelta(days=n)
            day = start + timedelta(days=29)
            series = []
            for i in range(37):
                offset = {
                    "flat": 0,
                    "rising": i,
                    "falling": -i,
                    "weekly": (0, 1, 0, -1, 1, 15, 12)[i % 7],
                    "noise": rng.randint(-9, 9),
                }[shape]
                series.append(125 + offset)
            history = [
                {
                    "date": (start + timedelta(days=i)).isoformat(),
                    "systolic_pressure": series[i],
                }
                for i in range(30)
            ]
            result = forecast(history, day, 7)
            chosen[result["metrics"]["systolic_pressure"]["method"]] += 1
            for prediction, actual in zip(
                result["predictions"], series[30:], strict=True
            ):
                model.append(abs(prediction["systolic_pressure"] - actual))
                base.append(abs(series[29] - actual))
        print(
            f"{shape:10} n={len(model)} selected_MAE={mean(model):.3f} last_MAE={mean(base):.3f} {dict(chosen)}"
        )


if __name__ == "__main__":
    run()
