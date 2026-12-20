"""Daily regression tests. Each test uses a disposable SQLite file and no demo data."""
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from threading import Barrier

import pytest
from flask import Flask, g, request
from sqlalchemy import event

from app.api import api_bp
from app.api.daily import resources
from app.extensions import db
from app.models import DailyRecord, DailyTask, DailyTaskTemplate, HealthAlert, User, VitalRecord
from app.services import demo_store


ROOT = "/api/v1"
DAILY = ROOT + "/daily-records"
TODAY = DAILY + "/today"
TEMPLATE = ROOT + "/daily-task-templates/current"


@pytest.fixture
def app(tmp_path, monkeypatch):
    app = Flask(__name__)
    app.config.update(
        TESTING=True,
        SQLALCHEMY_DATABASE_URI="sqlite:///" + (tmp_path / "daily.db").as_posix(),
    )
    db.init_app(app)
    app.register_blueprint(api_bp)
    app.day = "2026-12-31"
    monkeypatch.setattr(resources, "today_str", lambda: app.day)
    monkeypatch.setattr(demo_store, "today_str", lambda: app.day)

    @app.before_request
    def test_identity():
        g.identity = {"user_id": int(request.headers.get("Test-User", 1)), "role": "user"}

    with app.app_context():
        db.create_all()
        now = datetime.now()
        for uid in (1, 2):
            db.session.add(User(id=uid, username=str(uid), created_at=now, updated_at=now))
        db.session.commit()
    yield app
    with app.app_context():
        db.session.remove()
        db.engine.dispose()


@pytest.fixture
def client(app):
    return app.test_client()


def data(response):
    assert response.status_code in (200, 201), response.get_json()
    return response.get_json()["data"]


def template(day, *names):
    return {"effective_date": day, "items": [{"task_name": name} for name in names]}


def test_new_day_is_empty_and_backfill_cannot_replace_today(app, client):
    current = data(client.get(TODAY))
    assert current["record"]["health_score"] is None
    assert not current["record"]["summary"]
    assert current["vitals"] == {} and not current["alerts"]
    data(client.put(TEMPLATE, json=template(app.day, "散步")))
    historical = data(client.post(DAILY, json={"date": "2026-12-01"}))
    assert historical["tasks"][0]["task_name"] != "散步"
    with app.app_context():
        assert VitalRecord.query.count() == 0
        DailyTask.query.filter_by(daily_record_id=historical["record"]["id"]).delete()
        db.session.commit()
    assert data(client.get(DAILY + "?date=2026-12-01"))["tasks"] == []
    assert client.post(DAILY, json={"date": "2026-12-01"}).status_code == 409
    assert data(client.get(TEMPLATE))["items"][0]["task_name"] == "散步"
    with app.app_context():
        assert DailyTask.query.count() == 1


def test_template_rollover_and_completion(app, client):
    data(client.put(TEMPLATE, json=template(app.day, "散步", "喝水")))
    today = data(client.get(TODAY))
    task = today["tasks"][0]
    path = ROOT + f"/daily-tasks/{task['id']}"
    assert client.patch(path, json={"is_done": "false"}).status_code == 400
    done = data(client.patch(path, json={"is_done": True}))
    assert done["completed_at"]
    data(client.put(TEMPLATE, json=template(app.day, "散步", "散步", "写日记")))
    edited = data(client.get(TODAY))
    assert edited["tasks"][0] == done
    assert [t["is_done"] for t in edited["tasks"]] == [True, False, False]
    assert edited["record"]["completion_rate"] == 33
    generate = DAILY + f"/{today['record']['id']}/tasks/generate"
    assert client.post(generate, json={"date": "2027-01-01"}).status_code == 400
    assert data(client.post(generate, json={"date": app.day}))["generated_count"] == 0
    assert data(client.get(TODAY))["tasks"] == edited["tasks"]
    app.day = "2027-01-01"
    tomorrow = data(client.get(TODAY))
    assert client.patch(path, json={"is_done": False}).status_code == 400
    assert len(tomorrow["tasks"]) == 3 and not any(t["is_done"] for t in tomorrow["tasks"])
    for day in ("2026-12-31", "2027-01-02", "2027-1-1", None):
        assert client.put(TEMPLATE, json=template(day, "错误")).status_code == 400
    data(client.put(TEMPLATE, json=template(app.day, "新年")))
    assert data(client.get(DAILY + "?date=2026-12-31"))["tasks"] == edited["tasks"]
    assert data(client.get(TEMPLATE + "?date=2026-12-31"))["version_no"] == 2
    with app.app_context():
        versions = DailyTaskTemplate.query.all()
        assert len(versions) == 3
        assert all(not v.effective_to or v.effective_to >= v.effective_from for v in versions)


def test_vitals_calendar_and_ownership(app, client):
    other = {"Test-User": "2"}
    first = data(client.get(TODAY))
    second = data(client.get(TODAY, headers=other))
    path = DAILY + f"/{second['record']['id']}/vitals"
    assert client.patch(path, headers=other, json={
        "fasting_glucose": 8, "measured_at": "2026-12-31T16:00:00Z",
    }).status_code == 400
    assert client.patch(path, json={"fasting_glucose": 8}).status_code == 404
    for body in ({}, {"fasting_glucose": True}, {"systolic_pressure": 120.4}, {"remark": "x"}):
        assert client.patch(path, json=body, headers=other).status_code == 400
    data(client.patch(path, json={"diastolic_pressure": 102}, headers=other))
    calendar = DAILY + "/calendar?month=2026-12"
    assert data(client.get(calendar))["days"][0]["has_alert"] is False
    assert data(client.get(calendar, headers=other))["days"][0]["has_alert"] is True
    assert data(client.get(TODAY))["alerts"] == []
    assert client.patch(ROOT + f"/daily-tasks/{first['tasks'][0]['id']}",
                        json={"is_done": True}, headers=other).status_code == 404
    data(client.patch(path, json={"diastolic_pressure": 78}, headers=other))
    with app.app_context():
        assert HealthAlert.query.count() == 0
        assert VitalRecord.query.one().user_id == 2


@pytest.mark.parametrize("path", [
    DAILY + "?date=2026-02-29", DAILY + "?date=2026-1-01", DAILY + "/calendar?month=2026-13",
    DAILY + "/calendar?month=2026-1", TEMPLATE + "?date=bad", ROOT + "/alerts?date=bad",
])
def test_invalid_dates(client, path):
    assert client.get(path).status_code == 400


def test_food_validation_ownership_and_summary(client):
    record = data(client.get(TODAY))["record"]
    path = DAILY + f"/{record['id']}/meals"
    meal = {"meal_type": "lunch", "foods": [
        {"name": "米饭", "calories": "100", "salt": 0.1}, {"name": "青菜", "salt": 0.2},
    ]}
    meal_id = data(client.post(path, json=meal))["id"]
    edit = ROOT + f"/meals/{meal_id}"
    for foods in ([None], [{"name": None}], [{"name": "茶", "salt": -1}],
                  [{"name": "茶", "fat": "NaN"}], [{"name": "茶", "sugar": True}],
                  [{"name": "茶", "fat": 500000}] * 2):
        invalid = dict(meal, foods=foods)
        assert client.post(path, json=invalid).status_code == 400
        assert client.put(edit, json=invalid).status_code == 400
    assert client.delete(edit, headers={"Test-User": "2"}).status_code == 404
    assert client.get(path, headers={"Test-User": "2"}).status_code == 404
    summary = data(client.get(path))["summary"]
    assert summary == data(client.get(TODAY))["nutrition"]
    assert summary["calories"] == 100 and summary["salt"] == 0.3
    data(client.delete(edit))
    assert data(client.get(TODAY))["nutrition"]["calories"] == 0


def parallel(app, operation, count=4):
    barrier = Barrier(count)

    def run(index):
        client = app.test_client()
        barrier.wait(timeout=10)
        return operation(client, index)

    with ThreadPoolExecutor(max_workers=count) as pool:
        return list(pool.map(run, range(count)))


def test_concurrent_first_open_backfill_and_edits(app, client):
    records = parallel(app, lambda c, i: data(c.get(TODAY)))
    assert len({r["tasks"][0]["id"] for r in records}) == 1
    codes = parallel(app, lambda c, i: c.post(DAILY, json={"date": "2026-12-30"}).status_code)
    assert sorted(codes) == [201, 409, 409, 409]
    versions = parallel(app, lambda c, i: data(c.put(
        TEMPLATE, json=template(app.day, str(i), "散步")
    ))["version_no"])
    assert sorted(versions) == [3, 4, 5, 6]
    tasks = data(client.get(TODAY))["tasks"]
    assert tasks[0]["task_name"] == data(client.get(TEMPLATE))["items"][0]["task_name"]
    parallel(app, lambda c, i: data(c.patch(
        ROOT + f"/daily-tasks/{tasks[i]['id']}", json={"is_done": True}
    )), count=2)
    assert data(client.get(TODAY))["record"]["completion_rate"] == 100
    with app.app_context():
        assert DailyRecord.query.count() == 2
        assert DailyTask.query.count() == 3


def test_read_query_counts(app, client):
    record = data(client.get(TODAY))["record"]
    statements = []
    with app.app_context():
        event.listen(db.engine, "before_cursor_execute", lambda *args: statements.append(args[2]))
    for path, expected in ((TODAY, 5), (DAILY + "/calendar?month=2026-12", 1),
                           (DAILY + f"/{record['id']}/meals", 2)):
        statements.clear()
        data(client.get(path))
        assert len(statements) == expected
        assert all(sql.startswith("SELECT") for sql in statements)


def test_template_retries_and_midnight_while_waiting(app, client, monkeypatch):
    from app.repositories import DailyRepository

    body = template(app.day, "散步")
    first = data(client.put(TEMPLATE, json=body))
    assert data(client.put(TEMPLATE, json=body)) == first
    assert client.put(TEMPLATE, json={"items": body["items"]}).status_code == 400
    original_lock = DailyRepository.lock_user

    def rollover(user_id):
        original_lock(user_id)
        app.day = "2027-01-01"

    monkeypatch.setattr(DailyRepository, "lock_user", staticmethod(rollover))
    assert client.put(TEMPLATE, json=template(app.day, "旧页面")).status_code == 400
    assert data(client.get(TEMPLATE)) == first


def test_partial_writes_are_rolled_back(app, client, monkeypatch):
    from app.repositories import AlertRepository, TaskRepository

    def fail_write(*args, **kwargs):
        raise RuntimeError("simulated failure")

    original = data(client.get(TODAY))
    with monkeypatch.context() as scoped:
        scoped.setattr(TaskRepository, "ensure_tasks", fail_write)
        with pytest.raises(RuntimeError, match="simulated failure"):
            client.put(TEMPLATE, json=template(app.day, "未完成的版本"))
        with pytest.raises(RuntimeError, match="simulated failure"):
            client.post(DAILY, json={"date": "2026-12-30"})
    monkeypatch.setattr(AlertRepository, "sync_vitals", fail_write)
    with pytest.raises(RuntimeError, match="simulated failure"):
        client.patch(DAILY + f"/{original['record']['id']}/vitals", json={"fasting_glucose": 8})
    with app.app_context():
        assert DailyTaskTemplate.query.count() == DailyRecord.query.count() == 1
        assert VitalRecord.query.count() == 0
    assert data(client.get(TODAY)) == original
