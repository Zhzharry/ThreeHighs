"""Exercise the registered monitoring API with synthetic users and in-memory SQLite."""

from datetime import date, datetime, timedelta
from importlib import import_module

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations
from itsdangerous import URLSafeTimedSerializer

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import (
    DailyRecord,
    HealthReading,
    MedicalReport,
    ReportIndicator,
    User,
    VitalRecord,
)
from app.services import demo_store

PATH = "/api/v1/monitoring"
TODAY = date(2026, 6, 1)
NOW = datetime(2026, 6, 1, 19, 0)
BODY = {
    "date": TODAY.isoformat(),
    "time": "07:05",
    "context": "fasting",
    "glucose": 5.25,
}
METRICS = {
    "systolic_pressure",
    "diastolic_pressure",
    "pulse",
    "glucose",
    "tc",
    "tg",
    "ldl",
    "hdl",
}


class MonitoringConfig(Config):
    APP_ENV = "testing"
    TESTING = True
    SECRET_KEY = "monitoring-test-only"
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    AUTO_CREATE_TABLES = True
    UPLOAD_FOLDER = "./unused"
    SEED_DEMO = False
    RATELIMIT_STORAGE_URI = "memory://"
    AUTH_REQUIRED = True
    HEALTH_CONSENT_REQUIRED = False
    TOKEN_MAX_AGE_SECONDS = 3600


def identify(client, uid):
    serializer = URLSafeTimedSerializer(
        MonitoringConfig.SECRET_KEY, salt="wechat-login"
    )
    token = serializer.dumps({"role": "user", "user_id": uid, "token_version": 1})
    client.environ_base["HTTP_AUTHORIZATION"] = f"Bearer {token}"


@pytest.fixture
def client(monkeypatch):
    app = create_app(MonitoringConfig)
    monkeypatch.setattr(demo_store, "today_str", TODAY.isoformat)
    with app.app_context():
        assert db.engine.url.database == ":memory:"
        for uid in (1, 2):
            db.session.add(
                User(id=uid, username=f"test{uid}", created_at=NOW, updated_at=NOW)
            )
        db.session.commit()
        test_client = app.test_client()
        identify(test_client, 2)
        yield test_client
        db.session.remove()
        db.engine.dispose()


def data(response, status=200):
    assert response.status_code == status, response.get_data(as_text=True)
    assert response.json["code"] == 0
    return response.json["data"]


def test_login_and_health_consent(client):
    assert client.application.test_client().get(PATH).status_code == 401
    client.application.config["HEALTH_CONSENT_REQUIRED"] = True
    for response in (
        client.get(PATH),
        client.post(PATH, json=BODY),
        client.delete(PATH + "/1"),
    ):
        assert response.status_code == 403 and response.json["code"] == 40303
    assert HealthReading.query.count() == 0


@pytest.mark.parametrize("systolic", [75, 80])
def test_pressure_order_create_and_replace(client, systolic):
    invalid = {**BODY, "systolic_pressure": systolic, "diastolic_pressure": 80}
    good = data(client.post(PATH, json={**invalid, "systolic_pressure": 120}), 201)
    path = f"{PATH}/{good['id']}"
    for response in (client.post(PATH, json=invalid), client.put(path, json=invalid)):
        assert response.status_code == 400 and response.json["code"] == 40001
        assert response.json["message"] == "收缩压须高于舒张压"
    assert data(client.get(PATH))["entries"] == [good]
    single = data(client.put(path, json={**invalid, "diastolic_pressure": None}))
    assert single["flags"] == ["血压仅记录一项"]


def test_empty_window(client):
    result = data(client.get(PATH))
    assert result["date"] == TODAY.isoformat() and result["days"] == 30
    assert result["entries"] == []
    assert result["stats"].keys() == METRICS
    for stats in result["stats"].values():
        assert stats == {
            "count": 0,
            "avg": None,
            "min": None,
            "max": None,
            "latest": None,
            "latest_date": None,
        }
    assert DailyRecord.query.count() == HealthReading.query.count() == 0


def test_repeated_manual_and_full_replacement(client):
    first = data(client.post(PATH, json={**BODY, "note": "晨起", "pulse": 71}), 201)
    second = data(client.post(PATH, json={**BODY, "glucose": 5.26}), 201)
    assert first.keys() == METRICS | {
        "id",
        "date",
        "time",
        "note",
        "context",
        "source",
        "flags",
    }
    assert first["source"] == "manual" and first["flags"] == []
    assert first["id"] != second["id"] and first["tg"] is None
    result = data(client.get(PATH + "?days=1"))
    assert result["entries"] == [second, first]
    assert result["stats"]["glucose"] == {
        "count": 2,
        "avg": 5.26,
        "min": 5.25,
        "max": 5.26,
        "latest": 5.26,
        "latest_date": BODY["date"],
    }
    assert result["stats"]["pulse"]["latest"] == 71
    path = f"{PATH}/{first['id']}"
    assert client.put(path, json={**BODY, "glucose": -1}).status_code == 400
    assert data(client.get(PATH))["entries"][1] == first
    replacement = {
        "date": BODY["date"],
        "time": "18:20",
        "context": "after_exercise",
        "systolic_pressure": 133,
        "diastolic_pressure": 82,
    }
    updated = data(client.put(path, json=replacement))
    assert updated["id"] == first["id"]
    assert updated["pulse"] is updated["glucose"] is updated["note"] is None
    assert data(client.get(PATH))["entries"] == [updated, second]
    data(client.delete(path))
    assert client.delete(path).status_code == 404
    assert data(client.get(PATH))["entries"] == [second]


def test_latest_by_metric_and_context_filter(client):
    before = {
        "date": "2026-05-31",
        "time": "19:45",
        "context": "before_exercise",
        "pulse": 75,
        "glucose": 5.8,
        "tc": 4.507,
        "hdl": 1.1,
        "ldl": 2.11,
        "tg": 1.234,
    }
    row = data(client.post(PATH, json=before), 201)
    assert all(row[key] == value for key, value in before.items())
    assert row["flags"] == ["血糖未区分空腹或餐后"]
    later = data(client.post(PATH, json={**BODY, "time": "09:30"}), 201)
    earlier = data(client.post(PATH, json=BODY), 201)
    result = data(client.get(PATH))
    assert result["entries"] == [later, earlier, row]
    assert result["stats"]["pulse"]["latest_date"] == before["date"]
    assert result["stats"]["glucose"]["latest_date"] == BODY["date"]
    assert data(client.get(PATH + "?context=before_exercise"))["entries"] == [row]


def test_user_isolation_and_window_boundaries(client):
    identify(client, 1)
    private = data(client.post(PATH, json=BODY), 201)
    identify(client, 2)
    path = f"{PATH}/{private['id']}"
    for response in (client.put(path, json=BODY), client.delete(path)):
        assert response.status_code == 404 and response.json["code"] == 40401
    assert data(client.get(PATH + "?user_id=1"))["entries"] == []
    for offset in (0, 1, 89, 90):
        day = (TODAY - timedelta(days=offset)).isoformat()
        data(client.post(PATH, json={**BODY, "date": day}), 201)
    assert len(data(client.get(PATH + "?days=90"))["entries"]) == 3
    result = data(client.get(PATH + "?date=2026-05-31&days=1"))
    assert [row["date"] for row in result["entries"]] == ["2026-05-31"]
    identify(client, 1)
    assert data(client.get(PATH))["entries"] == [private]


@pytest.mark.parametrize(
    "query",
    [
        "date=2026-06-02",
        "date=2026-02-29",
        "date=20260601",
        "date=",
        "date=1000-01-01",
        "days=0",
        "days=91",
        "days=1.5",
        "days=abc",
        "context=unknown",
    ],
)
def test_invalid_window(client, query):
    response = client.get(f"{PATH}?{query}")
    assert response.status_code == 400 and response.json["code"] == 40001


@pytest.mark.parametrize(
    "change",
    [
        {"date": None},
        {"date": "2026-06-02"},
        {"time": "24:00"},
        {"time": "12:60"},
        {"time": "6:05"},
        {"context": []},
        {"context": "unsupported"},  # random is supported since V1.7
        {"glucose": None},
        {"pulse": False},
        {"pulse": 70.1},
        {"systolic_pressure": 120.5},
        {"glucose": "NaN"},
        {"glucose": 0},
        {"glucose": 5.1234},
        {"tg": -2},
        {"tc": "5mg/dL"},
        {"hdl": []},
        {"ldl": 100},
        {"note": "x" * 501},
        {"user_id": 1},
        {"source": "report"},
        {"id": 42},
        {"flags": []},
        {"unit": "mg/dL"},
    ],
)
def test_invalid_body(client, change):
    response = client.post(PATH, json={**BODY, **change})
    assert response.status_code == 400 and response.json["code"] == 40001
    assert HealthReading.query.count() == 0


def daily(uid=2, owner=2, age=0, **values):
    day = TODAY - timedelta(days=age)
    row = DailyRecord(user_id=uid, record_date=day, created_at=NOW, updated_at=NOW)
    db.session.add(row)
    db.session.flush()
    db.session.add(
        VitalRecord(daily_record_id=row.id, user_id=owner, created_at=NOW, **values)
    )
    db.session.commit()


def test_daily_context_and_demo_fields(client):
    daily(
        measured_at=NOW,
        systolic_pressure=128,
        diastolic_pressure=80,
        demo_fields=["diastolic_pressure"],
        fasting_glucose=5.5,
        postprandial_glucose=7.2,
    )
    daily(uid=1, fasting_glucose=5)
    daily(owner=1, age=1, fasting_glucose=5)
    daily(age=2, measured_at=NOW, fasting_glucose=5)
    daily(age=3, fasting_glucose=5, demo_fields=["fasting_glucose"])
    manual = data(client.post(PATH, json=BODY), 201)
    result = data(client.get(PATH))
    assert len(result["entries"]) == 4
    daily_rows = {e["context"]: e for e in result["entries"] if e["source"] == "daily"}
    assert daily_rows["other"]["systolic_pressure"] == 128
    assert daily_rows["other"]["diastolic_pressure"] is None
    assert daily_rows["other"]["flags"] == ["血压仅记录一项"]
    assert daily_rows["other"]["time"] is None
    assert daily_rows["postmeal"]["glucose"] == 7.2
    assert result["stats"]["glucose"]["count"] == 3
    fasting = data(client.get(PATH + "?context=fasting"))
    assert fasting["entries"] == [manual, daily_rows["fasting"]]
    assert fasting["stats"]["glucose"]["avg"] == 5.38
    for e in daily_rows.values():
        assert client.delete(f"{PATH}/{e['id']}").status_code == 404
    assert data(client.get(PATH)) == result


def test_legacy_seed_partial_edit(client):
    identify(client, 1)
    db.session.get(User, 1).openid = "demo-openid"
    seed = demo_store.store.vitals_by_record_id[102]
    measured = datetime.combine(
        TODAY, datetime.fromisoformat(seed["measured_at"]).time()
    )
    db.session.add(
        DailyRecord(
            id=102, user_id=1, record_date=TODAY, created_at=NOW, updated_at=NOW
        )
    )
    db.session.flush()
    db.session.add(
        VitalRecord(
            id=seed["id"],
            user_id=1,
            daily_record_id=102,
            created_at=measured,
            measured_at=measured,
            systolic_pressure=seed["systolic_pressure"],
            diastolic_pressure=seed["diastolic_pressure"],
            fasting_glucose=5.7,
            postprandial_glucose=seed["postprandial_glucose"],
        )
    )
    db.session.commit()
    (only,) = data(client.get(PATH))["entries"]
    assert only["context"] == "fasting" and only["glucose"] == 5.7


def report(items, uid=2, owner=2, status="completed", **fields):
    row = MedicalReport(
        user_id=uid,
        file_name="fake.pdf",
        file_type="pdf",
        report_date=TODAY,
        uploaded_at=NOW,
        status=status,
        **fields,
    )
    db.session.add(row)
    db.session.flush()
    for name, code, value, unit, flag in items:
        db.session.add(
            ReportIndicator(
                user_id=owner,
                report_id=row.id,
                indicator_name=name,
                indicator_code=code,
                value=value,
                unit=unit,
                result_status=flag,
                created_at=NOW,
            )
        )
    db.session.commit()
    return row


def test_report_ownership_units_and_flags(client):
    items = [
        ("总胆固醇（TC）", None, "4.50", "mmol/L", "normal"),
        ("TG", "TG", "1.54", "mmol/l", "high"),
        ("LDL-C", "LDL", "2.133", "mmol / L", "abnormal"),
        ("高密度脂蛋白胆固醇", None, "1.0", "ｍｍｏｌ／Ｌ", "low"),
    ]
    report(items, status="review_pending")
    report(items, status="rejected")
    report(items, uid=1)
    report(items, owner=1)
    report(items, file_url="/storage/uploads/demo-report.pdf")
    report(items, source="demo")
    report(
        [
            ("TC", None, "200", "mg/dL", "high"),
            ("TG", None, "<1.5", "mmol/L", "normal"),
            ("HDL", None, "1.5", None, "normal"),
            ("LDL", "TC", "2.3", "mmol/L", "normal"),
            ("总胆固醇（TG）", None, "2.3", "mmol/L", "normal"),
            ("非高密度脂蛋白胆固醇", None, "3.3", "mmol/L", "high"),
            ("非高密度脂蛋白胆固醇", "HDL-C", "3.3", "mmol/L", "high"),
            ("血糖", "GLU", "5.6", "mmol/L", "normal"),
        ]
    )
    real = report(items)
    result = data(client.get(PATH))
    (entry,) = result["entries"]
    assert (
        entry["source"] == "report"
        and entry["context"] == "lab"
        and entry["time"] is None
    )
    assert [entry[k] for k in ("tc", "tg", "ldl", "hdl")] == [4.5, 1.54, 2.133, 1]
    assert set(entry["flags"]) == {
        "报告标记 TG 偏高",
        "报告标记 HDL-C 偏低",
        "报告标记 LDL-C 异常",
    }
    assert result["stats"]["ldl"]["latest"] == 2.133
    path = f"{PATH}/{entry['id']}"
    assert (
        client.put(path, json=BODY).status_code
        == client.delete(path).status_code
        == 404
    )
    assert data(client.get(PATH)) == result
    real.status = "archived"
    db.session.commit()
    assert data(client.get(PATH))["entries"] == []


def test_repeated_lipids_and_unknown_time(client):
    report([("TG", None, str(value), "mmol/L", "normal") for value in (1.4, 1.6)])
    manual = data(
        client.post(PATH, json={"date": BODY["date"], "time": None, "tg": 1.5}), 201
    )
    assert manual["time"] is None and manual["context"] == "other"
    result = data(client.get(PATH + "?context=lab"))
    assert len({r["id"] for r in result["entries"]}) == 2
    assert result["stats"]["tg"]["count"] == 2 and result["stats"]["tg"]["avg"] == 1.5
    assert data(client.get(PATH))["stats"]["tg"]["count"] == 3


def test_migration_round_trip():
    migration = import_module("migrations.versions.f10000000002_health_readings")
    assert migration.down_revision == "f10000000001"
    engine = sa.create_engine("sqlite:///:memory:")
    with engine.begin() as connection:
        User.__table__.create(connection)
        with Operations.context(MigrationContext.configure(connection)):
            migration.upgrade()
            table = HealthReading.__table__
            inspector = sa.inspect(connection)
            assert {col["name"] for col in inspector.get_columns(table.name)} == set(
                table.c.keys()
            )
            assert (
                inspector.get_foreign_keys(table.name)[0]["referred_table"] == "users"
            )
            assert inspector.get_indexes(table.name)[0]["column_names"] == [
                "user_id",
                "reading_date",
                "reading_time",
            ]
            migration.downgrade()
            assert not sa.inspect(connection).has_table(table.name)
    engine.dispose()
