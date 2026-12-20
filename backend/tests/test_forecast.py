"""Only in-memory SQLite and deterministic synthetic series. Never call create_app()."""
from datetime import date, datetime, timedelta
from math import sin, tau
from random import Random
from statistics import mean, median

import pytest
from flask import Flask, g

from app.api import api_bp
from app.extensions import db
from app.models import DailyRecord, User, VitalRecord
from app.services import demo_store
from app.services.forecast import LIMITS, forecast


TODAY = date(2026, 3, 3)
TREND = "/api/v1/trends/vitals"
PREDICT = "/api/v1/predictions/vitals"
BP = "systolic_pressure"
GLU = "fasting_glucose"


@pytest.fixture
def client(monkeypatch):
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:")
    db.init_app(app)
    app.register_blueprint(api_bp)
    monkeypatch.setattr(demo_store, "today_str", TODAY.isoformat)

    @app.before_request
    def identify():
        g.identity = {"user_id": 2, "role": "user"}

    with app.app_context():
        assert db.engine.url.database == ":memory:"
        for model in (User, DailyRecord, VitalRecord):
            model.__table__.create(db.engine)
        for uid in (1, 2):
            db.session.add(User(id=uid, username=str(uid), created_at=TODAY, updated_at=TODAY))
        db.session.commit()
        yield app.test_client()
        db.session.remove()
        db.engine.dispose()


def record(age, uid=2, owner=None, **fields):
    day = TODAY - timedelta(days=age)
    row = DailyRecord(user_id=uid, record_date=day, created_at=day, updated_at=day)
    db.session.add(row)
    db.session.flush()
    if fields:
        db.session.add(VitalRecord(user_id=owner or uid, daily_record_id=row.id,
                                   created_at=day, **fields))
    db.session.commit()


def get(client, path):
    response = client.get(path)
    assert response.status_code == 200 and response.json["code"] == 0
    return response.json["data"]


def test_empty_and_read_only(client):
    for length in (7, 30, 90):
        points = get(client, f"{TREND}?range={length}d")["points"]
        assert len(points) == length
        assert all(p[k] is None for p in points for k in LIMITS)
    data = get(client, PREDICT)
    assert data["status"] == "insufficient_data" and data["predictions"] == []
    assert DailyRecord.query.count() == VitalRecord.query.count() == 0


def test_gaps_dates_and_ownership(client):
    record(4, fasting_glucose=6.7, postprandial_glucose=8.5)
    record(3)
    record(2, owner=1, systolic_pressure=150)
    record(1, uid=1, owner=2, systolic_pressure=180)
    record(1, measured_at=TODAY + timedelta(days=1), fasting_glucose=6.1)
    record(0, systolic_pressure=133, diastolic_pressure=0)
    data = get(client, TREND + "?start_date=2026-02-27&end_date=2026-03-03&user_id=1")
    points = data["points"]
    assert data["range"] == "custom"
    assert data["sample_counts"][GLU] == data["sample_counts"][BP] == 1
    assert [p["date"] for p in points] == [(TODAY - timedelta(days=i)).isoformat() for i in range(4, -1, -1)]
    assert [p[BP] for p in points] == [None, None, None, None, 133]
    assert [p[GLU] for p in points] == [6.7, None, None, None, None]
    assert points[0]["postprandial_glucose"] == 8.5
    assert points[-1]["diastolic_pressure"] is None
    assert get(client, TREND + "?end_date=2026-02-27")["points"][-1] == points[0]


def test_legacy_seed_partial_edit(client):
    db.session.get(User, 1).openid = "demo-openid"
    seed = demo_store.store.vitals_by_record_id[102]
    created = datetime.combine(TODAY, datetime.fromisoformat(seed["measured_at"]).time())
    db.session.add(DailyRecord(id=102, record_date=TODAY, user_id=1, created_at=created, updated_at=created))
    db.session.flush()
    vital = VitalRecord(id=seed["id"], user_id=1, daily_record_id=102, created_at=created,
                        measured_at=created, **{k: seed[k] for k in LIMITS})
    db.session.add(vital)
    db.session.commit()
    point = demo_store.store.trends(user_id=1)["points"][-1]
    assert all(point[field] is None for field in LIMITS)
    vital.fasting_glucose = 5.9
    db.session.commit()
    point = demo_store.store.trends(user_id=1)["points"][-1]
    assert point[GLU] == 5.9 and point[BP] is None


@pytest.mark.parametrize("url", [
    TREND + "?range=10d", TREND + "?start_date=2026-02-29", TREND + "?end_date=2026-03-04",
    TREND + "?start_date=2026-03-01&end_date=2026-02-28", TREND + "?start_date=2025-12-01",
    PREDICT + "?days=0", PREDICT + "?days=31", PREDICT + "?days=abc", PREDICT + "?days=1.2",
])
def test_invalid_params(client, url):
    response = client.get(url)
    assert response.status_code == 400 and response.json["code"] == 40001


def test_prediction_thresholds_and_user(client):
    for age in range(7):
        record(age, uid=1, systolic_pressure=173, fasting_glucose=8.8)
    assert get(client, PREDICT + "?user_id=1")["predictions"] == []
    for age in range(1, 7):
        record(age, systolic_pressure=120, fasting_glucose=6.0)
    record(-1, systolic_pressure=160)
    record(30, systolic_pressure=180)
    assert get(client, PREDICT)["predictions"] == []
    record(0, systolic_pressure=144)
    data = get(client, PREDICT + "?days=3")
    assert data["status"] == "partial" and data["metrics"][BP]["sample_count"] == 7
    assert data["metrics"][GLU]["status"] == "insufficient_data"
    assert [p["date"] for p in data["predictions"]] == ["2026-03-04", "2026-03-05", "2026-03-06"]
    for p in data["predictions"]:
        assert p[BP] == 125 and p[GLU] is p["risk_level"] is None
    assert get(client, PREDICT + "?days=8")["predictions"] == []


def test_stale_and_complete(client):
    for age in range(4, 11):
        record(age, systolic_pressure=125, diastolic_pressure=83, fasting_glucose=6.3, postprandial_glucose=7.8)
    data = get(client, PREDICT)
    assert data["predictions"] == [] and data["metrics"][BP]["status"] == "stale"
    record(3, systolic_pressure=125, diastolic_pressure=83, fasting_glucose=6.3, postprandial_glucose=7.8)
    data = get(client, PREDICT)
    assert data["status"] == "ok" and len(data["predictions"]) == 7
    assert data["predictions"][0][GLU] == 6.3


def test_replay_ignores_future_and_duplicate_days():
    rows = [{"date": (TODAY - timedelta(days=i)).isoformat(), BP: 122} for i in range(30)]
    future = {"date": (TODAY + timedelta(days=1)).isoformat(), BP: 200}
    assert forecast(rows[:6] * 3 + [future], TODAY, 7)["predictions"] == []
    baseline = forecast(rows, TODAY, 30)
    assert baseline == forecast([future, *reversed(rows)], TODAY, 30)
    assert len(baseline["predictions"]) == 30
    assert all(p[BP] == 122 for p in baseline["predictions"])
    assert forecast(rows[:-1], TODAY, 30)["predictions"] == []


def test_calendar_age_weights():
    rows = [{"date": (TODAY - timedelta(days=i)).isoformat(), BP: 100}
            for i in range(4, 25, 4)]
    rows.append({"date": TODAY.isoformat(), BP: 150})
    # Weights are 1, 1/2, ... 1/64. Moving observations closer changes the estimate.
    assert forecast(rows, TODAY, 1)["predictions"][0][BP] == 125
    for i in range(6):
        rows[i]["date"] = (TODAY - timedelta(days=i + 1)).isoformat()
    assert forecast(rows, TODAY, 1)["predictions"][0][BP] == 111


def synthetic(rng, person):
    # Stable, linear drift, level shifts, weekly pattern. Independent missingness per field.
    scales = [(128, 5), (82, 3), (6.2, .35), (8.1, .55)]
    offsets = [rng.uniform(-1, 1) for _ in LIMITS]
    direction = (-1, 1)[(person // 4) % 2]
    for t in range(93):
        signal = (0, t / 25, 1.8 * ((t // 17) % 2), sin(tau * t / 7))[person % 4]
        point = {"date": (TODAY + timedelta(days=t)).isoformat()}
        for field, (base, scale), offset in zip(LIMITS, scales, offsets):
            noise = rng.gauss(0, 1) + (rng.choice([-4, 4]) if rng.random() < .03 else 0)
            value = base + scale * (offset + direction * signal + noise)
            value = round(value, 1) if field.endswith("glucose") else round(value)
            point[field] = None if rng.random() < (.7 if person % 5 == 0 else .2) else value
        yield point


def test_synthetic_benchmark():
    rng = Random(20260817)
    series = [list(synthetic(rng, i)) for i in range(80)]
    for split, cuts in [("validation", range(30, 58, 7)), ("test", range(58, 87, 7))]:
        for field in LIMITS:
            errors = {name: [] for name in ("last", "mean7", "median7", "ewma")}
            total = 0
            for rows in series:
                for cut in cuts:
                    train = rows[cut - 30:cut]
                    result = forecast(train, date.fromisoformat(train[-1]["date"]), 7)
                    targets = [p[field] for p in rows[cut:cut + 7] if p[field] is not None]
                    total += len(targets)
                    if result["metrics"][field]["status"] != "ok":
                        continue
                    recent = [p[field] for p in train if p[field] is not None][-7:]
                    digits = 1 if field.endswith("glucose") else 0
                    estimates = (recent[-1], round(mean(recent), digits), round(median(recent), digits),
                                 result["predictions"][0][field])
                    for name, estimate in zip(errors, estimates):
                        errors[name].extend(abs(y - estimate) for y in targets)
            n = len(errors["ewma"])
            assert 0 < n < total and all(len(e) == n for e in errors.values())
            print(split, field, f"{n}/{total}", {k: round(mean(e), 4) for k, e in errors.items()})
