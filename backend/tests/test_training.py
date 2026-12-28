"""Isolated training routes, synthetic identities and disposable SQLite only."""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from importlib import import_module
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Barrier

import pytest
from alembic.migration import MigrationContext
from alembic.operations import Operations
from app import create_app
from app.config import Config
from app.extensions import db
from app.models.training import Workout, WorkoutPlan
from app.models.user import User, UserConsent
from app.services import demo_store
from itsdangerous import URLSafeTimedSerializer
from sqlalchemy import inspect

WORKOUTS = "/api/v1/fitness/workouts"
PLANS = "/api/v1/fitness/plans"
DAY = "2026-08-17"
TEST_SECRET = "training-tests-only"


def headers(uid, role="user"):
    signer = URLSafeTimedSerializer(TEST_SECRET, salt="wechat-login")
    token = signer.dumps({"role": role, "user_id": uid, "token_version": 1})
    return {"Authorization": f"Bearer {token}"}


OTHER = headers(2)


@pytest.fixture
def app(monkeypatch, request):
    with TemporaryDirectory(dir=Path(__file__).resolve().parents[1]) as folder:
        path = Path(folder) / "training.db"

        class TrainingConfig(Config):
            APP_ENV = "testing"
            TESTING = True
            AUTH_REQUIRED = HEALTH_CONSENT_REQUIRED = AUTO_CREATE_TABLES = True
            RATELIMIT_ENABLED = SEED_DEMO = PERSIST_DEMO_STATE = False
            RATELIMIT_STORAGE_URI = "memory://"
            SECRET_KEY = TEST_SECRET
            UPLOAD_FOLDER = str(path.parent / "uploads")
            SQLALCHEMY_DATABASE_URI = (
                "sqlite:///" + path.as_posix()
                if getattr(request, "param", None) == "file"
                else "sqlite://"
            )

        app = create_app(TrainingConfig)
        app.day = DAY
        monkeypatch.setattr(demo_store, "today_str", lambda: app.day)
        with app.app_context():
            now = datetime(2026, 8, 17)
            for uid in (1, 2, 3):
                db.session.add(
                    User(id=uid, username=str(uid), created_at=now, updated_at=now)
                )
            db.session.flush()
            for uid in (1, 2):
                db.session.add(
                    UserConsent(
                        user_id=uid,
                        health_data_consent=True,
                        privacy_policy_version=TrainingConfig.PRIVACY_POLICY_VERSION,
                        user_agreement_version=TrainingConfig.USER_AGREEMENT_VERSION,
                        health_data_consent_version=TrainingConfig.HEALTH_DATA_CONSENT_VERSION,
                        accepted_at=now,
                        created_at=now,
                        updated_at=now,
                    )
                )
            db.session.commit()
        try:
            yield app
        finally:
            with app.app_context():
                db.session.remove()
                db.engine.dispose()


@pytest.fixture
def client(app):
    client = app.test_client()
    client.environ_base["HTTP_AUTHORIZATION"] = headers(1)["Authorization"]
    return client


def data(response):
    body = response.get_json()
    assert response.status_code in (200, 201) and body["code"] == 0, body
    return body["data"]


def exercise(mode="per_side", name="哑铃推举", n=1, **fields):
    return {
        "name": name,
        "mode": mode,
        "equipment": "哑铃",
        "sets": [{"weight_kg": 40, "reps": 8, **fields} for _ in range(n)],
    }


def workout(**fields):
    return {
        "name": "训练",
        "weight_kg": 70,
        "duration_min": 60,
        "date": DAY,
        "intensity": "general",
        "exercises": [exercise(n=4)],
        **fields,
    }


def plan(name="上肢"):
    return {"items": [{"weekday": 1, "name": name, "exercises": [exercise()]}]}


def test_full_roundtrip_and_replacement(client):
    body = workout(
        exercises=[exercise(n=4, rpe=7.5, rest_seconds=60, note="首轮")], note="备注"
    )
    response = client.post(WORKOUTS, json={**body, "user_id": 2, "active_kcal": 888})
    assert response.status_code == 201
    saved = data(response)
    assert saved == {
        **body,
        "id": saved["id"],
        "distance_km": None,
        "volume_kg": 2560,
        "sets_count": 4,
        "gross_kcal": 245,
        "active_kcal": 175,
        "met": 3.5,
    }
    assert data(client.get(WORKOUTS))["items"] == [saved]
    url = f"{WORKOUTS}/{saved['id']}"
    assert client.put(url, json=workout(duration_min=0)).status_code == 400
    assert data(client.get(WORKOUTS))["items"] == [saved]
    other = workout(
        date="2026-08-15",
        intensity="vigorous",
        duration_min=30,
        exercises=[exercise("total")],
    )
    replaced = data(client.put(url, json=other))
    assert replaced["id"] == saved["id"] and replaced["note"] == ""
    assert replaced["volume_kg"] == 320 and replaced["sets_count"] == 1
    assert replaced["gross_kcal"] == 210 and replaced["active_kcal"] == 175
    assert data(client.get(WORKOUTS))["items"] == [replaced]
    assert data(client.delete(url)) == {"id": saved["id"]}
    assert client.delete(url).status_code == 404
    assert data(client.get(WORKOUTS))["summary"] == dict.fromkeys(
        [
            "volume_kg",
            "sets_count",
            "duration_min",
            "active_kcal",
            "gross_kcal",
            "count",
        ],
        0,
    )


@pytest.mark.parametrize(
    "kind,met", [("walk", 3.8), ("run", 8.5), ("cycle", 6.8), ("swim", 5.8)]
)
def test_cardio(client, kind, met):
    body = workout(intensity=kind, exercises=[], distance_km=2.125, duration_min=30)
    saved = data(client.post(WORKOUTS, json=body))
    assert saved["volume_kg"] == saved["sets_count"] == 0
    assert saved["met"] == met and saved["gross_kcal"] == pytest.approx(met * 35)
    assert saved["active_kcal"] == pytest.approx((met - 1) * 35)
    assert data(client.get(WORKOUTS))["items"] == [saved]


def test_modes_and_rounding(client):
    exercises = [
        exercise("single"),
        exercise("total"),
        exercise("bodyweight", weight_kg=0),
        exercise("bodyweight", weight_kg=2.25),
        exercise("assisted"),
        exercise("timed", reps=0, seconds=30),
    ]
    saved = data(
        client.post(
            WORKOUTS,
            json=workout(
                intensity="circuit",
                duration_min=1,
                weight_kg=60.06,
                exercises=exercises,
            ),
        )
    )
    assert saved["volume_kg"] == 658 and saved["sets_count"] == 6
    assert saved["gross_kcal"] == 5.01 and saved["active_kcal"] == 4.00
    assert data(client.get(WORKOUTS))["items"] == [saved]


def test_exact_filter_summary_pagination_and_digest(client):
    exercises = [
        exercise(name="Press"),
        exercise("total", "Press"),
        exercise(name="press"),
        exercise(name="Press 2"),
    ]
    ids = []
    for day in (DAY, "2026-08-16", DAY):
        ids.append(
            data(client.post(WORKOUTS, json=workout(date=day, exercises=exercises)))[
                "id"
            ]
        )
    result = data(client.get(WORKOUTS + "?page_size=1"))
    assert result["items"][0]["id"] == ids[2]
    assert result["total"] == 3 and result["summary"]["sets_count"] == 12
    assert result["summary"]["volume_kg"] == 6720
    assert (
        data(client.get(WORKOUTS + f"?start_date={DAY}&end_date={DAY}"))["total"] == 2
    )
    filtered = data(client.get(WORKOUTS + "?exercise=Press&page_size=1&page=2"))
    assert filtered["total"] == 3
    assert filtered["summary"] == {
        "count": 3,
        "sets_count": 6,
        "volume_kg": 2880,
        "duration_min": 180,
        "active_kcal": 525,
        "gross_kcal": 735,
    }
    (item,) = filtered["items"]
    assert item["exercises"] == exercises[:2] and item["id"] == ids[0]
    assert item["volume_kg"] == 960 and item["sets_count"] == 2
    assert filtered["digest"] == [
        {"date": "2026-08-16", "count": 1, "volume_kg": 960, "sets_count": 2},
        {"date": DAY, "count": 2, "volume_kg": 1920, "sets_count": 4},
    ]
    assert data(client.get(WORKOUTS + "?exercise=Pre"))["total"] == 0
    assert data(client.get(WORKOUTS + "?page=2"))["items"] == []
    assert len(data(client.get(WORKOUTS))["items"][0]["exercises"]) == 4


def test_identity_and_ownership(client, app):
    for url in (WORKOUTS, PLANS):
        assert app.test_client().get(url).status_code == 401
        assert client.get(url, headers=headers(1, "admin")).status_code == 403
        assert client.get(url, headers=headers(3)).get_json()["code"] == 40303
    saved = data(client.post(WORKOUTS, json=workout(user_id=2)))
    url = f"{WORKOUTS}/{saved['id']}"
    assert client.put(url, json=workout(), headers=OTHER).status_code == 404
    assert client.delete(url, headers=OTHER).status_code == 404
    assert data(client.get(WORKOUTS, headers=OTHER))["total"] == 0
    assert data(client.get(WORKOUTS))["items"] == [saved]
    data(client.put(PLANS, json=plan()))
    assert data(client.get(PLANS, headers=OTHER)) == {"items": []}
    data(client.put(PLANS, json=plan("另一人"), headers=OTHER))
    assert data(client.get(PLANS)) == plan()


@pytest.mark.parametrize(
    "fields",
    [
        {"duration_min": 1441},
        {"duration_min": False},
        {"duration_min": 1.2},
        {"weight_kg": "70"},
        {"weight_kg": float("nan")},
        {"weight_kg": float("inf")},
        {"weight_kg": 60.001},
        {"weight_kg": 19.99},
        {"weight_kg": 300.01},
        {"distance_km": -1},
        {"note": "a" * 501},
        {"date": "2026-02-30"},
        {"date": "20260817"},
        {"date": "2026-08-18"},
        {"date": []},
        {"name": "  "},
        {"intensity": []},
        {"intensity": "bad"},
        {"exercises": []},
        {"exercises": [None]},
        {"exercises": [exercise("unknown")]},
        {"exercises": [exercise("timed")]},
        {"exercises": [exercise("timed", seconds=0)]},
        {"exercises": [exercise(n=0)]},
        {"exercises": [exercise(weight_kg=-1)]},
        {"exercises": [exercise(reps=0)]},
        {"exercises": [exercise(reps=1.2)]},
        {"exercises": [exercise(completed=False)]},
        {"exercises": [exercise(done=False)]},
        {"exercises": [exercise(rpe=0)]},
        {"exercises": [exercise(rest_seconds=-1)]},
        {"exercises": [exercise(rpe=11)]},
        {"exercises": [exercise(n=70)] * 3},
    ],
)
def test_rejected_workouts(client, fields):
    response = client.post(WORKOUTS, json=workout(**fields))
    assert response.status_code == 400 and response.get_json()["code"] == 40001
    assert data(client.get(WORKOUTS))["total"] == 0


def test_query_limits(client):
    for query in (
        "start_date=2024-01-01&end_date=2025-01-01",
        "start_date=2026-08-18",
        "page=0",
        "page_size=101",
        "page=1.5",
        "exercise=",
        "end_date=2026-2-2",
    ):
        assert client.get(WORKOUTS + "?" + query).status_code == 400
    assert (
        client.get(WORKOUTS + "?start_date=2024-01-01&end_date=2024-12-31").status_code
        == 200
    )
    assert client.get(PLANS + "?date=2026-02-29").status_code == 400


def test_plan_versions_history_and_clear(client, app):
    assert data(client.put(PLANS, json=plan())) == plan()
    replacement = plan("下肢")
    data(client.put(PLANS, json=replacement))
    assert data(client.get(PLANS + "?date=2026-08-16")) == {"items": []}
    assert data(client.get(PLANS + "?date=2026-08-18")) == replacement
    for bad in (
        {"items": plan()["items"] * 2},
        {"items": [dict(plan()["items"][0], weekday=8)]},
        {"items": [dict(plan()["items"][0], exercises=[exercise(reps=-1)])]},
        dict(plan(), effective_date="2026-08-16"),
        {},
        [],
    ):
        assert client.put(PLANS, json=bad).status_code == 400
    assert data(client.get(PLANS)) == replacement
    app.day = "2026-08-19"
    data(client.put(PLANS, json={"items": []}))
    assert data(client.get(PLANS)) == {"items": []}
    assert data(client.get(PLANS + "?date=2026-08-18")) == replacement
    with app.app_context():
        assert WorkoutPlan.query.count() == 2
        assert Workout.query.count() == 0


@pytest.mark.parametrize("app", ["file"], indirect=True)
def test_concurrent_first_save_and_delete(app, client):
    barrier = Barrier(2)

    def save(name):
        with app.test_client() as worker:
            barrier.wait(timeout=5)
            return data(worker.put(PLANS, json=plan(name), headers=headers(1)))

    saved = data(client.post(WORKOUTS, json=workout()))

    def remove(_):
        with app.test_client() as worker:
            barrier.wait(timeout=5)
            return worker.delete(
                f"{WORKOUTS}/{saved['id']}", headers=headers(1)
            ).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        assert list(pool.map(save, ["A", "B"])) == [plan("A"), plan("B")]
        assert sorted(pool.map(remove, range(2))) == [200, 404]
    with app.app_context():
        assert WorkoutPlan.query.one().items in (plan("A")["items"], plan("B")["items"])
        assert Workout.query.count() == 0


def test_training_migration(app, client):
    migration = import_module("migrations.versions.f10000000001_training")
    assert (migration.revision, migration.down_revision) == (
        "f10000000001",
        "e2b0455df021",
    )
    with (
        app.app_context(),
        db.engine.begin() as conn,
        Operations.context(MigrationContext.configure(conn)),
    ):
        progress = import_module("migrations.versions.f40000000001_progress")
        progress.downgrade()
        migration.downgrade()
        assert not inspect(conn).has_table("workouts")
        assert not inspect(conn).has_table("workout_plans")
        migration.upgrade()
        assert "grade_pct" not in {c["name"] for c in inspect(conn).get_columns("workouts")}
        progress.upgrade()
        for model in (Workout, WorkoutPlan):
            columns = inspect(conn).get_columns(model.__tablename__)
            assert [c["name"] for c in columns] == list(model.__table__.columns.keys())
            assert (
                inspect(conn).get_foreign_keys(model.__tablename__)[0]["referred_table"]
                == "users"
            )
    data(client.post(WORKOUTS, json=workout()))
    data(client.put(PLANS, json=plan()))


def test_training_weight_is_a_snapshot(client):
    for kg in (20, 300):
        saved = data(client.post(WORKOUTS, json=workout(weight_kg=kg)))
        assert saved["weight_kg"] == kg
    before = data(client.get(WORKOUTS))
    data(
        client.put(
            "/api/v1/me/health-profile", json={"weight_kg": 75, "height_cm": 170}
        )
    )
    data(
        client.put("/api/v1/fitness/measurements", json={"date": DAY, "weight_kg": 72})
    )
    data(
        client.put(
            "/api/v1/fitness/goal",
            json={"start_kg": 72, "target_kg": 70, "target_date": "2026-09-20"},
        )
    )
    assert data(client.get(WORKOUTS)) == before
    overview = data(client.get("/api/v1/fitness/overview?days=1"))
    assert overview["energy"]["active_kcal"] == before["summary"]["active_kcal"] == 800
