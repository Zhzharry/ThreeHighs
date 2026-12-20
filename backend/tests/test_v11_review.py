"""V1.1 独立契约回归。只调用公开路由，旧版表仅用于构造合成样本。"""

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import ClassVar
from uuid import uuid4

import pytest
from app import create_app
from app.config import Config
from app.extensions import db
from app.models import (
    DailyRecord,
    MealRecord,
    MedicalReport,
    ReportIndicator,
    User,
    VitalRecord,
)

API = "/api/v1"
WORK = API + "/fitness/workouts"
PLANS = API + "/fitness/plans"
OVERVIEW = API + "/fitness/overview"
BODY = API + "/fitness/measurements"
GOAL = API + "/fitness/goal"
ENERGY = API + "/fitness/energy"
MON = API + "/monitoring"
CONSENT = API + "/me/consents"
ACCEPT = {"privacy_policy_accepted": True, "user_agreement_accepted": True, "health_data_consent": True}
METRICS = ("systolic_pressure", "diastolic_pressure", "pulse", "glucose", "tc", "tg", "ldl", "hdl")
TODAY = datetime.now(timezone(timedelta(hours=8))).date()


def day(ago=0):
    return (TODAY - timedelta(days=ago)).isoformat()


@pytest.fixture
def app():
    def connect():
        conn = sqlite3.connect(":memory:")
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    class Review(Config):
        APP_ENV = "testing"
        TESTING = AUTO_CREATE_TABLES = DOMAIN_REPOSITORIES_ENABLED = True
        AUTH_REQUIRED = TOKEN_VERSION_REQUIRED = HEALTH_CONSENT_REQUIRED = True
        SEED_DEMO = PERSIST_DEMO_STATE = RATELIMIT_ENABLED = False
        RATELIMIT_STORAGE_URI = "memory://"
        SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        SQLALCHEMY_ENGINE_OPTIONS: ClassVar = {"creator": connect}
        SQLALCHEMY_BINDS: ClassVar = {}
        UPLOAD_FOLDER = "unused-v11-review"
        SECRET_KEY = uuid4().hex
        WECHAT_LOGIN_MODE = "mock"
        ADMIN_USERNAME = ADMIN_PASSWORD = "review-admin"
        ADMIN_PASSWORD_HASH = ""

    instance = create_app(Review)
    with instance.app_context():
        assert db.session.execute(db.text("PRAGMA database_list")).first()[2] == ""
        assert db.session.scalar(db.text("PRAGMA foreign_keys")) == 1
        assert User.query.count() == 0
    try:
        yield instance
    finally:
        with instance.app_context():
            db.session.remove()
            db.engine.dispose()


def envelope(response):
    body = response.get_json(silent=True)
    assert isinstance(body, dict), (response.request.path, response.status_code)
    assert {"code", "message", "data"} <= body.keys() and isinstance(body["message"], str)
    return body


def ok(response):
    body = envelope(response)
    assert response.status_code in (200, 201) and body["code"] == 0, (
        response.request.method,
        response.request.path,
        response.status_code,
        body,
    )
    return body["data"]


def denied(response, statuses=(400,), code=None):
    body = envelope(response)
    assert response.status_code in statuses and body["code"] != 0, (
        response.request.method,
        response.request.path,
        response.status_code,
        body,
    )
    assert body["data"] is None
    if code is not None:
        assert body["code"] == code


def login(app, name, consent=True):
    client = app.test_client()
    app.config["WECHAT_MOCK_OPENID"] = "v11-" + name
    result = ok(client.post(API + "/auth/wechat-login", json={"code": uuid4().hex, "nickname": name}))
    client.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + result["token"]
    if consent:
        assert ok(client.put(CONSENT, json=ACCEPT))["required_complete"]
    return client


@pytest.fixture
def user(app):
    return login(app, "alice")


def read(client, path, **query):
    return ok(client.get(path, query_string=query))


def history(client, start=29, end=0, **options):
    return read(client, WORK, start_date=day(start), end_date=day(end), **options)


def overview(client, ago=0, days=30):
    return read(client, OVERVIEW, date=day(ago), days=days)


def monitor(client, ago=0, days=30):
    result = read(client, MON, date=day(ago), days=days)
    assert (result["date"], result["days"]) == (day(ago), days)
    assert set(METRICS) <= result["stats"].keys()
    for item in result["entries"]:
        assert {"id", "date", "time", "context", "note", "source", "flags", *METRICS} <= item.keys()
        assert isinstance(item["flags"], list) and all(isinstance(f, str) for f in item["flags"])
    return result


def lift(name="自定义推举", mode="per_side", kg=40, reps=8, count=4, **extras):
    return {
        "name": name,
        "mode": mode,
        "equipment": "哑铃",
        "sets": [dict(weight_kg=kg, reps=reps, **extras) for _ in range(count)],
    }


def workout(ago=0, **fields):
    return {
        "date": day(ago),
        "name": "力量 A",
        "weight_kg": 80,
        "duration_min": 40,
        "intensity": "general",
        "exercises": [lift()],
        "note": "训练记录",
    } | fields


def plan(weekday=1, name="计划 A"):
    return {"items": [{"weekday": weekday, "name": name, "exercises": [lift()]}]}


def reading(ago=0, time="08:00", context="fasting", **metrics):
    return dict(date=day(ago), time=time, context=context, **metrics)


def assert_fields(actual, expected):
    """容许服务器补空字段或生成 ID，所有提交的字段和列表顺序必须保留。"""
    if isinstance(expected, dict):
        for key, value in expected.items():
            assert key in actual, key
            assert_fields(actual[key], value)
    elif isinstance(expected, list):
        assert len(actual) == len(expected)
        for row, value in zip(actual, expected):
            assert_fields(row, value)
    else:
        assert actual == expected


@pytest.mark.parametrize(
    "identity", ["anonymous", "admin", "unconsented", "withdrawn", "expired_policy"]
)
def test_health_access_for_all_methods(app, identity):
    if identity == "anonymous":
        client, expected = app.test_client(), (401, 40101)
    elif identity == "admin":
        client, expected = app.test_client(), (403, 40301)
        data = ok(
            client.post(
                API + "/auth/admin-login", json={"username": "review-admin", "password": "review-admin"}
            )
        )
        client.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + data["token"]
    else:
        client, expected = login(app, "alice", identity != "unconsented"), (403, 40303)
        if identity == "withdrawn":
            ok(client.post(CONSENT + "/withdraw", json={"confirmation": "撤回授权"}))
        if identity == "expired_policy":
            app.config["HEALTH_DATA_CONSENT_VERSION"] += "-changed"

    routes = {
        WORK: ("GET", "POST"),
        WORK + "/1": ("PUT", "DELETE"),
        PLANS: ("GET", "PUT"),
        OVERVIEW: ("GET",),
        BODY: ("PUT",),
        BODY + "/" + day(): ("DELETE",),
        GOAL: ("PUT", "DELETE"),
        ENERGY: ("PUT",),
        MON: ("GET", "POST"),
        MON + "/1": ("PUT", "DELETE"),
    }
    failures = {}
    for path, methods in routes.items():
        for method in methods:
            response = client.open(path, method=method)
            body = envelope(response)
            if (response.status_code, body["code"]) != expected or body["data"] is not None:
                failures[method, path] = (response.status_code, body["code"])
    assert not failures, failures


def test_full_workout_snapshot_and_modes(user):
    exercises = [
        lift(rest_seconds=75, rpe=8, note="动作备注"),
        lift("总重", "total", 22.5, 6, 2),
        lift("单臂", "single", 10, 9, 1),
        lift("负重自重", "bodyweight", 5, 4, 1),
        lift("自重", "bodyweight", 0, 12, 1),
        lift("辅助", "assisted", 30, 8, 1),
        lift("计时", "timed", 8, 1, 1, seconds=45),
    ]
    submitted = workout(1, exercises=exercises)
    saved = ok(user.post(WORK, json=submitted))
    assert saved["id"]
    assert_fields(saved, submitted)
    assert (saved["volume_kg"], saved["sets_count"]) == (2560 + 270 + 90 + 20, 11)
    assert saved["met"] > 1 and saved["gross_kcal"] > saved["active_kcal"] > 0
    ok(user.put(BODY, json={"date": day(), "weight_kg": 65, "height_cm": 171}))
    ok(user.put(PLANS, json=plan()))
    assert history(user)["items"] == [saved]


def test_repeated_exercise_counts_session_only_once(user):
    moves = [lift(count=1), lift("另一动作"), lift(kg=15, reps=10, count=2)]
    saved = ok(user.post(WORK, json=workout(exercises=moves)))
    result = history(user, exercise="自定义推举")
    assert result["total"] == 1
    assert_fields(result["items"][0]["exercises"], [moves[0], moves[2]])
    assert_fields(
        result["summary"],
        {
            "volume_kg": 1240,
            "sets_count": 3,
            "count": 1,
            "duration_min": 40,
            "active_kcal": saved["active_kcal"],
            "gross_kcal": saved["gross_kcal"],
        },
    )


def test_exact_exercise_and_summary_before_page(user):
    # 插入顺序故意打乱。名称含通配符，另有近似名和同场其他动作。
    target = "推_举%"
    for ago in (1, 3, 0, 2):
        moves = [lift("推A举加重"), lift("其他动作", "total", 20, 2, 1)]
        if ago:
            moves.append(lift(target))
        ok(user.post(WORK, json=workout(ago, exercises=moves)))
    first = history(user, start=2, exercise=target, page=1, page_size=1)
    second = history(user, start=2, exercise=target, page=2, page_size=1)
    for ago, result in enumerate((first, second), 1):
        assert result["total"] == 2 and len(result["items"]) == 1
        row = result["items"][0]
        assert row["date"] == day(ago)
        assert_fields(row["exercises"], [lift(target)])
        assert (row["volume_kg"], row["sets_count"]) == (2560, 4)
        assert_fields(
            result["summary"], {"count": 2, "volume_kg": 5120, "sets_count": 8, "duration_min": 80}
        )
    assert first["summary"] == second["summary"]
    assert history(user, exercise="推")["total"] == 0
    all_rows = history(user, page=1, page_size=50)
    assert [row["date"] for row in all_rows["items"]] == [day(i) for i in range(4)]
    for key in ("volume_kg", "sets_count", "duration_min", "gross_kcal", "active_kcal"):
        assert all_rows["summary"][key] == pytest.approx(sum(r[key] for r in all_rows["items"]), abs=0.2)


@pytest.mark.parametrize("intensity", ["walk", "run", "cycle", "swim"])
def test_cardio_replacement_is_atomic(user, intensity):
    saved = ok(user.post(WORK, json=workout(1)))
    path = f"{WORK}/{saved['id']}"
    bad = workout(exercises=[lift(), lift("末组错误", reps=-1)])
    denied(user.put(path, json=bad))
    assert history(user)["items"] == [saved]
    cardio = workout(intensity=intensity, exercises=[], distance_km=2.5, name="有氧")
    ok(user.put(path, json=cardio))
    result = history(user)
    assert_fields(result["items"], [cardio | {"id": saved["id"], "volume_kg": 0, "sets_count": 0}])
    assert result["items"][0]["gross_kcal"] > result["items"][0]["active_kcal"] > 0
    assert overview(user)["training_dates"] == [day()]
    ok(user.delete(path))
    assert history(user)["total"] == 0 and overview(user)["training_dates"] == []
    denied(user.put(path, json=cardio), (404,))


@pytest.mark.parametrize(
    "invalid",
    [
        {"intensity": "unknown"},
        {"duration_min": 0},
        {"weight_kg": -1},
        {"distance_km": -1},
        {"date": "2025-02-29"},
        {"exercises": [lift(mode="unknown")]},
        {"exercises": [lift(count=0)]},
        {"exercises": [lift(kg=-1)]},
        {"exercises": [lift(reps=True)]},
        {"exercises": [lift(reps=1.5)]},
        {"exercises": [lift(rest_seconds=-1)]},
        {"exercises": [lift(), None]},
        {"exercises": [lift(completed=False)]},
        {"exercises": []},
    ],
)
def test_invalid_workout_does_not_leave_partial_rows(user, invalid):
    denied(user.post(WORK, json=workout(**invalid)))
    assert history(user)["items"] == []


def test_plans_effective_today_and_do_not_modify_completed_sets(user, app):
    other = login(app, "bob")
    prior = read(user, PLANS, date=day(1))
    untouched = read(other, PLANS, date=day())
    first = plan()
    first["items"].extend(plan(7, "周末")["items"])
    ok(user.put(PLANS, json=first))
    current = read(user, PLANS, date=day())
    assert_fields(sorted(current["items"], key=lambda item: item["weekday"]), first["items"])
    saved = ok(user.post(WORK, json=workout()))
    for invalid in (plan(0), plan(8)):
        denied(user.put(PLANS, json=invalid))
        assert read(user, PLANS, date=day()) == current
    ok(user.put(PLANS, json=plan(3, "替换")))
    assert_fields(read(user, PLANS, date=day()), plan(3, "替换"))
    assert read(user, PLANS, date=day(1)) == prior
    assert read(other, PLANS, date=day()) == untouched
    assert history(user)["items"] == [saved]


@pytest.mark.parametrize("path,limit", [(MON, 90), (OVERVIEW, 366)])
def test_days_limits(user, path, limit):
    for valid in (1, limit):
        assert read(user, path, date=day(), days=valid)["date"] == day()
    for bad in (0, -1, limit + 1, "1.5", "abc"):
        denied(user.get(path, query_string={"date": day(), "days": bad}))
    denied(user.get(path, query_string={"date": "2025-02-29", "days": 1}))


def test_history_inclusive_range(user):
    ok(user.post(WORK, json=workout(365)))
    assert history(user, start=365)["total"] == 1
    assert history(user, start=364)["total"] == 0
    for start, end in ((366, 0), (0, 1)):
        denied(user.get(WORK, query_string={"start_date": day(start), "end_date": day(end)}))


def test_measurement_replacement_calendar_mean_and_goal(user, app):
    other = login(app, "bob")
    before = overview(other)
    for ago, kg in [(0, 77), (7, 90), (3, 75), (6, 78), (0, 72)]:
        ok(
            user.put(
                BODY,
                json={
                    "date": day(ago),
                    "weight_kg": kg,
                    "height_cm": 180,
                    "waist_cm": 81,
                    "body_fat_pct": 22.5,
                },
            )
        )
    result = overview(user)
    assert_fields(result, {"date": day(), "weight_kg": 72, "height_cm": 180, "goal": None})
    assert [row["date"] for row in result["measurements"]] == [day(i) for i in (7, 6, 3, 0)]
    latest = result["measurements"][-1]
    assert_fields(
        latest, {"weight_kg": 72, "waist_cm": 81, "body_fat_pct": 22.5, "height_cm": 180, "avg7_kg": 75}
    )
    assert latest["bmi"] == pytest.approx(72 / 1.8**2, abs=0.05)
    assert overview(user, days=1)["measurements"] == [latest]
    snapshot = overview(user, ago=3)
    assert snapshot["weight_kg"] == 75
    assert all(row["date"] <= day(3) for row in snapshot["measurements"])
    target = {"start_kg": 76, "target_kg": 68, "target_date": day(-120)}
    ok(user.put(GOAL, json=target))
    assert_fields(overview(user)["goal"], target | {"start_date": day(), "progress_pct": 50})
    assert overview(user, ago=3) == snapshot
    assert overview(other) == before
    ok(user.delete(GOAL))
    assert overview(user)["goal"] is None
    ok(user.delete(BODY + "/" + day()))
    assert [m["date"] for m in overview(user)["measurements"]] == [day(i) for i in (7, 6, 3)]
    assert overview(user, ago=3) == snapshot


@pytest.mark.parametrize(
    "path,body",
    [
        (BODY, {"date": day(), "weight_kg": 0}),
        (BODY, {"date": day(), "weight_kg": 70, "body_fat_pct": 101}),
        (BODY, {"date": day(), "weight_kg": 70, "height_cm": -170}),
        (GOAL, {"start_kg": 75, "target_kg": -1, "target_date": day(-90)}),
        (GOAL, {"start_kg": 75, "target_kg": 70, "target_date": day(1)}),
        (ENERGY, {"date": day(), "baseline_kcal": 2000, "complete": "false"}),
        (ENERGY, {"date": day(), "baseline_kcal": -1, "complete": True}),
    ],
)
def test_invalid_ledger_writes_preserve_overview(user, path, body):
    before = overview(user)
    denied(user.put(path, json=body))
    assert overview(user) == before


def seed_daily(app, ago, *, calories=None, **vitals):
    with app.app_context():
        owner = User.query.filter_by(openid="v11-alice").one().id
        stamp = datetime.combine(TODAY - timedelta(days=ago), datetime.min.time()) + timedelta(hours=8)
        daily = DailyRecord(user_id=owner, record_date=stamp.date(), created_at=stamp, updated_at=stamp)
        db.session.add(daily)
        db.session.flush()
        keys = {"user_id": owner, "daily_record_id": daily.id, "created_at": stamp}
        if calories is not None:
            foods = json.dumps([{"name": "合成餐", "amount": "一份", "calories": calories}])
            db.session.add(
                MealRecord(
                    **keys, meal_type="lunch", food_text=foods, calories=calories, updated_at=stamp
                )
            )
        if vitals:
            db.session.add(VitalRecord(**keys, measured_at=stamp, **vitals))
        db.session.commit()


def test_weight_override_then_delete_preserves_daily_source(app, user):
    seed_daily(app, 1, weight_kg=73, demo_fields=[])
    prior = overview(user)
    assert prior["weight_kg"] == 73
    ok(user.put(BODY, json={"date": day(1), "weight_kg": 75}))
    assert_fields(overview(user)["measurements"], [{"date": day(1), "weight_kg": 75, "avg7_kg": 75}])
    ok(user.delete(BODY + "/" + day(1)))
    assert overview(user) == prior


def test_demo_weight_cannot_hide_last_real_weight_outside_chart(app, user):
    seed_daily(app, 45, weight_kg=73, demo_fields=[])
    prior = overview(user)
    assert prior["measurements"] == [] and prior["weight_kg"] == 73
    seed_daily(app, 40, weight_kg=90, demo_fields=["weight_kg"])
    assert overview(user)["weight_kg"] == prior["weight_kg"]


def test_incomplete_food_does_not_create_deficit(user):
    ledger = {"date": day(), "baseline_kcal": 2100, "complete": True}
    denied(user.put(ENERGY, json=ledger))
    assert overview(user)["energy"]["deficit_kcal"] is None


def test_energy_complete_active_only_and_recalculation(app, user):
    seed_daily(app, 0, calories=1600)
    seed_daily(app, 1, calories=750)
    other = login(app, "bob")
    original = overview(other)
    sessions = [ok(user.post(WORK, json=workout(intensity=i))) for i in ("circuit", "vigorous")]
    ok(user.post(WORK, json=workout(1)))
    active = sum(row["active_kcal"] for row in sessions)
    ledger = {"date": day(), "baseline_kcal": 2100, "complete": False}
    ok(user.put(ENERGY, json=ledger))
    current = overview(user)
    assert current["training_dates"] == [day(1), day()]
    energy = current["energy"]
    assert_fields(
        energy, {"intake_kcal": 1600, "baseline_kcal": 2100, "complete": False, "deficit_kcal": None}
    )
    assert energy["active_kcal"] == pytest.approx(active, abs=0.1)
    ok(user.put(ENERGY, json=ledger | {"complete": True}))
    energy = overview(user)["energy"]
    assert energy["complete"] is True
    assert energy["deficit_kcal"] == pytest.approx(500 + active, abs=0.1)
    ok(user.delete(f"{WORK}/{sessions[0]['id']}"))
    assert overview(user)["energy"]["deficit_kcal"] == pytest.approx(
        500 + sessions[1]["active_kcal"], abs=0.1
    )
    assert overview(other) == original


@pytest.mark.parametrize("kind", ["workout", "monitoring"])
def test_other_user_cannot_read_update_or_delete(app, user, kind):
    other = login(app, "bob")
    if kind == "workout":
        path, body, replacement = WORK, workout(), workout(name="越权修改")

        def rows(client):
            return history(client)["items"]
    else:
        path, body, replacement = MON, reading(glucose=5.2), reading(glucose=7.2)

        def rows(client):
            return monitor(client)["entries"]

    ok(user.post(path, json=body))
    initial = rows(user)
    assert len(initial) == 1 and rows(other) == []
    item = f"{path}/{initial[0]['id']}"
    denied(other.put(item, json=replacement), (403, 404))
    denied(other.delete(item), (403, 404))
    assert rows(user) == initial and rows(other) == []


def test_same_date_different_owners(app, user):
    other = login(app, "bob")
    for client, kg in ((user, 70), (other, 80)):
        ok(client.put(BODY, json={"date": day(), "weight_kg": kg}))
        ok(client.put(GOAL, json={"start_kg": kg, "target_kg": kg - 5, "target_date": day(-90)}))
        ok(client.put(ENERGY, json={"date": day(), "baseline_kcal": kg * 25, "complete": False}))
    snapshot = overview(user)
    assert snapshot["measurements"][-1]["weight_kg"] == 70
    assert snapshot["goal"]["target_kg"] == 65
    assert snapshot["energy"]["baseline_kcal"] == 1750
    ok(other.delete(BODY + "/" + day()))
    ok(other.delete(GOAL))
    assert overview(user) == snapshot


def assert_stats(result, metric, values, latest_date):
    # values 按时间从新到旧，只含该指标的非空样本。
    stats = result["stats"][metric]
    assert_fields(
        stats,
        {
            "count": len(values),
            "latest": values[0] if values else None,
            "latest_date": latest_date,
            "min": min(values, default=None),
            "max": max(values, default=None),
        },
    )
    if values:
        assert stats["avg"] == pytest.approx(sum(values) / len(values), abs=0.05)
    else:
        assert stats["avg"] is None


def test_repeat_readings_descending_sparse_stats_and_edit(user):
    rows = [
        reading(1, "19:30", "evening", systolic_pressure=124, diastolic_pressure=78, pulse=70),
        reading(1, "07:15", "morning", systolic_pressure=120, diastolic_pressure=76, pulse=68),
        reading(2, "23:59", "other", glucose=6.2, pulse=72),
        reading(0, "00:00", "fasting", glucose=5.4, note="合成测量"),
        reading(3, glucose=8.1),
    ]
    for row in rows:
        ok(user.post(MON, json=row))
    result = monitor(user, days=3)
    entries = result["entries"]
    assert_fields(entries, [rows[i] | {"source": "manual"} for i in (3, 0, 1, 2)])
    assert len({row["id"] for row in entries}) == 4
    assert_stats(result, "systolic_pressure", [124, 120], day(1))
    assert_stats(result, "diastolic_pressure", [78, 76], day(1))
    assert_stats(result, "glucose", [5.4, 6.2], day())
    assert_stats(result, "pulse", [70, 68, 72], day(1))
    assert_stats(result, "tc", [], None)
    assert all(entries[0][k] is None for k in METRICS if k != "glucose")
    assert monitor(user, ago=1, days=1)["entries"] == entries[1:3]
    path = f"{MON}/{entries[0]['id']}"
    denied(user.put(path, json=reading(time="24:30", glucose=6.1)))
    assert monitor(user, days=3) == result
    changed = reading(1, "20:15", "postmeal", glucose=7.2)
    ok(user.put(path, json=changed))
    edited = monitor(user, days=3)
    assert_fields(edited["entries"][0], changed | {"id": entries[0]["id"]})
    assert_stats(edited, "glucose", [7.2, 6.2], day(1))
    ok(user.delete(path))
    assert monitor(user, days=3)["entries"] == entries[1:]
    assert_stats(monitor(user, days=3), "glucose", [6.2], day(2))


def test_manual_source_and_flags_cannot_be_forged(user):
    row = reading(glucose=5.5, source="report", flags=["伪造"], id=999)
    response = user.post(MON, json=row)
    if response.status_code == 400:
        denied(response)
        assert monitor(user)["entries"] == []
    else:
        ok(response)
        saved = monitor(user)["entries"][0]
        assert saved["source"] == "manual" and "伪造" not in saved["flags"] and saved["id"] != 999


def test_same_minute_duplicates_have_independent_ids(user):
    for context in ("before_exercise", "after_exercise", "after_exercise"):
        ok(user.post(MON, json=reading(89, context=context, pulse=80)))
    result = monitor(user, days=90)
    assert len({row["id"] for row in result["entries"]}) == 3
    assert_stats(result, "pulse", [80, 80, 80], day(89))
    assert monitor(user, days=89)["entries"] == []


@pytest.mark.parametrize(
    "row",
    [
        reading(note="无指标"),
        reading(time="25:00", pulse=60),
        reading(time="08:60", glucose=6),
        reading(context="invalid", glucose=5),
        reading(glucose=-1),
        reading(pulse=True),
        reading(glucose=5) | {"date": "2025-02-29"},
        reading(tc=-1, hdl=1.2),
    ],
)
def test_invalid_reading_is_not_partially_saved(user, row):
    denied(user.post(MON, json=row))
    assert monitor(user)["entries"] == []


def seed_report(app, ago, status, lipids, unit="mmol/L"):
    with app.app_context():
        owner = User.query.filter_by(openid="v11-alice").one().id
        stamp = datetime.fromisoformat(day(ago))
        report = MedicalReport(
            user_id=owner,
            file_name="synthetic.pdf",
            file_type="pdf",
            report_date=stamp.date(),
            status=status,
            uploaded_at=stamp,
        )
        db.session.add(report)
        db.session.flush()
        names = {
            "TC": "总胆固醇",
            "TG": "甘油三酯",
            "LDL-C": "低密度脂蛋白胆固醇",
            "HDL-C": "高密度脂蛋白胆固醇",
        }
        for code, value in lipids.items():
            db.session.add(
                ReportIndicator(
                    report_id=report.id,
                    user_id=owner,
                    indicator_code=code,
                    indicator_name=names[code],
                    value=str(value),
                    unit=unit,
                    result_status="unknown",
                    created_at=stamp,
                )
            )
        db.session.commit()


def test_daily_context_demo_exclusion_and_manual_coexistence(app, user):
    seed_daily(
        app,
        1,
        systolic_pressure=122,
        diastolic_pressure=78,
        fasting_glucose=5.2,
        postprandial_glucose=7.2,
        demo_fields=[],
    )
    seed_daily(app, 2, fasting_glucose=8.8, postprandial_glucose=6.2, demo_fields=["fasting_glucose"])
    ok(user.post(MON, json=reading(1, "21:05", "postmeal", glucose=7.6)))
    result = monitor(user)
    daily = [r for r in result["entries"] if r["source"] == "daily"]
    assert sorted(
        (r["date"], r["context"], r["glucose"]) for r in daily if r["glucose"] is not None
    ) == [(day(2), "postmeal", 6.2), (day(1), "fasting", 5.2), (day(1), "postmeal", 7.2)]
    assert_stats(result, "systolic_pressure", [122], day(1))
    assert_stats(result, "diastolic_pressure", [78], day(1))
    assert result["stats"]["glucose"]["count"] == 4
    assert result["stats"]["glucose"]["avg"] == pytest.approx(6.55, abs=0.05)
    assert monitor(login(app, "bob"))["entries"] == []


def test_completed_lipids_only_and_manual_lab(app, user):
    seed_report(app, 2, "completed", {"TC": 4.6, "TG": 1.4, "LDL-C": 2.6, "HDL-C": 1.2})
    seed_report(app, 1, "review_pending", {"TC": 8.3})
    seed_report(app, 1, "rejected", {"TG": 3.1})
    seed_report(app, 30, "completed", {"TC": 7.1})
    ok(user.post(MON, json=reading(context="lab", tc=4.8, tg=1.6, ldl=2.8, hdl=1.4)))
    result = monitor(user)
    assert any(
        row["source"] == "report" and row["context"] == "lab" and row["date"] == day(2)
        for row in result["entries"]
    )
    for metric, values in {
        "tc": [4.8, 4.6],
        "tg": [1.6, 1.4],
        "ldl": [2.8, 2.6],
        "hdl": [1.4, 1.2],
    }.items():
        assert_stats(result, metric, values, day())
    assert monitor(login(app, "bob"))["entries"] == []


def test_unknown_report_unit_not_passed_as_mmol(app, user):
    seed_report(app, 1, "completed", {"TC": 5.1}, unit="unrecognized")
    assert_stats(monitor(user), "tc", [], None)


@pytest.mark.parametrize("source", ["daily", "report"])
def test_imported_entry_cannot_target_manual_row(app, user, source):
    # 三张表的整数主键均可能从 1 开始。源记录 ID 不能误删同号手工记录。
    seed_daily(app, 1, fasting_glucose=5.1, demo_fields=[])
    seed_report(app, 2, "completed", {"TC": 4.6})
    ok(user.post(MON, json=reading(glucose=6.3)))
    snapshot = monitor(user)
    imported = [r for r in snapshot["entries"] if r["source"] == source]
    assert imported
    for row in imported:
        if row["id"] is None:
            continue
        path = f"{MON}/{row['id']}"
        denied(user.put(path, json=reading(glucose=7.1)), (400, 403, 404, 405))
        denied(user.delete(path), (400, 403, 404, 405))
    assert monitor(user) == snapshot
