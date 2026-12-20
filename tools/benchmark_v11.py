"""Deterministic input, local Flask test client + SQLite. No external data or servers."""
from pathlib import Path
from statistics import median
from time import perf_counter
import sys

from sqlalchemy import event

root = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(root / "backend"), str(root / "backend/tests")]
import test_v11_review as suite  # noqa: E402
from app.models import BodyMeasurement, HealthReading, User  # noqa: E402
from datetime import date  # noqa: E402


def benchmark(app):
    client = suite.login(app, "benchmark")
    with app.app_context():
        owner = User.query.one().id
        for i in range(366):
            day = date.fromisoformat(suite.day(i))
            if i % 5 != 2:
                suite.db.session.add(BodyMeasurement(user_id=owner, record_date=day,
                                     height_cm=180, weight_kg=80 + i % 7))
            if i < 90:
                for j, context in enumerate(("fasting", "postmeal", "before_exercise", "after_exercise")):
                    suite.db.session.add(HealthReading(user_id=owner, reading_date=day,
                      reading_time=f"{j + 10}:00", context=context, glucose=5 + j, pulse=78 + i % 10))
        suite.db.session.commit()
    for i in range(90):
        suite.ok(client.post(suite.WORK, json=suite.workout(i)))

    statements = []
    with app.app_context():
        event.listen(suite.db.engine, "before_cursor_execute", lambda *args: statements.append(1))

    def run(label, callback, n=11):
        check = callback()
        times = []
        for _ in range(n):
            statements.clear()
            t = perf_counter()
            result = callback()
            times.append(1000 * (perf_counter() - t))
            assert result == check
        print(f"{label:25s} n={n:2d} SQL={len(statements):3d} median={median(times):7.2f} ms "
              f"range=[{min(times):.2f}, {max(times):.2f}]")
        return check

    print("Flask test client + memory SQLite, synthetic data, single client, warm reads")
    def daily():
        return [row for i in reversed(range(30)) for row in suite.overview(client, i, 1)["measurements"]]
    by_day = run("30 daily calls", daily, 5)
    combined = run("30-day batch", lambda: suite.overview(client, days=30)["measurements"])
    assert by_day == combined and len(combined) == 24
    print("PASS identical weights, dates and trailing seven-day averages on 24 observed days")
    run("366-day batch", lambda: suite.overview(client, days=366))
    readings = run("90 days monitoring", lambda: suite.monitor(client, days=90))
    assert len(readings["entries"]) == 360
    assert readings["stats"]["glucose"]["count"] == 360
    workouts = run("90 days by exercise", lambda: suite.history(client, start=89, exercise="自定义推举"))
    assert workouts["total"] == 90 and workouts["summary"]["volume_kg"] == 90 * 2560
    print("PASS 360 manual observations and 90 workouts; exact name and all-page totals")


if __name__ == "__main__":
    fixture = suite.app.__wrapped__()
    try:
        benchmark(next(fixture))
    finally:
        fixture.close()
