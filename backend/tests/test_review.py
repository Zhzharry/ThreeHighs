"""独立交叉审查。只用内存 SQLite、合成数据及本地登录，不读取项目数据库。"""
import sqlite3
from datetime import datetime
from uuid import uuid4

import pytest
from flask_migrate import upgrade

from app import create_app
from app.api.ai import resources as ai
from app.api.daily import resources as daily
from app.config import Config
from app.extensions import db
from app.models import Announcement, AppState, DailyRecord, User, UserLoginEvent, VitalRecord
from app.repositories import ReportRepository
from app.services import demo_store
from app.services.report_files import ReportError
from app.services.report_indicators import extract_indicators


API = "/api/v1"
TODAY = API + "/daily-records/today"
CONSENTS = API + "/me/consents"
ACCEPT = dict(privacy_policy_accepted=True, user_agreement_accepted=True, health_data_consent=True)


@pytest.fixture
def factory(monkeypatch):
    # 同一测试的两个应用模拟重启。最后一个连接关闭后，内存库随之消失。
    uri = f"file:review-{uuid4().hex}?mode=memory&cache=shared"
    apps = []

    def connect():
        connection = sqlite3.connect(uri, uri=True)
        assert connection.execute("PRAGMA database_list").fetchone()[2] == ""
        connection.execute("PRAGMA foreign_keys=ON")
        return connection

    class Review(Config):
        APP_ENV = "testing"
        TESTING = True
        SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        SQLALCHEMY_ENGINE_OPTIONS = {"creator": connect}
        SQLALCHEMY_BINDS = {}
        AUTO_CREATE_TABLES = False
        UPLOAD_FOLDER = "unused-review-uploads"
        SEED_DEMO = False
        DOMAIN_REPOSITORIES_ENABLED = PERSIST_DEMO_STATE = True
        AUTH_REQUIRED = TOKEN_VERSION_REQUIRED = HEALTH_CONSENT_REQUIRED = True
        SECRET_KEY = uuid4().hex
        RATELIMIT_STORAGE_URI = "memory://"
        RATELIMIT_ENABLED = False
        WECHAT_LOGIN_MODE = "mock"
        ADMIN_USERNAME = ADMIN_PASSWORD = "review-only"
        ADMIN_PASSWORD_HASH = ""

    def start(seed=False, persist=True):
        class Run(Review):
            SEED_DEMO = seed
            PERSIST_DEMO_STATE = persist

        app = create_app(Run)
        apps.append(app)
        return app

    # 隔离 migrations/env.py 的日志配置，避免替换其他测试的处理器。
    monkeypatch.setattr("logging.config.fileConfig", lambda *a, **kw: None)
    yield start
    for app in apps:
        with app.app_context():
            db.session.remove()
            db.engine.dispose()


@pytest.fixture
def app(factory):
    app = factory()
    with app.app_context():
        assert db.engine.url.database == ":memory:"
        upgrade()
        assert db.session.scalar(db.text("PRAGMA foreign_keys")) == 1
        assert User.query.filter_by(role="user").count() == 0
        assert DailyRecord.query.count() == VitalRecord.query.count() == 0
    return app


def data(response):
    assert response.status_code in (200, 201), response.json
    assert response.json["code"] == 0
    return response.json["data"]


def login(app, name, consent=True):
    client = app.test_client()
    app.config["WECHAT_MOCK_OPENID"] = "review-" + name
    result = data(client.post(API + "/auth/wechat-login", json={"code": uuid4().hex, "nickname": name}))
    client.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + result["token"]
    if consent:
        assert data(client.put(CONSENTS, json=ACCEPT))["required_complete"]
    return client


@pytest.mark.parametrize("seed", [False, True])
def test_old_schema_can_reach_migration_command(factory, seed):
    original = factory()
    with original.app_context():
        upgrade(revision="645d5533beda")
        assert AppState.query.count() == 0
    # flask db upgrade 也需要先完成 create_app。
    pending = factory(seed=seed)
    with pending.app_context():
        assert AppState.query.count() == 0
        upgrade()
        assert User.query.filter_by(role="user").count() == 0


def test_upgrade_and_restart_preserve_identity(app, factory):
    login(app, "first")
    restarted = factory()
    with restarted.app_context():
        upgrade()
        assert User.query.filter_by(openid="review-first").one().username == "first"
        assert DailyRecord.query.count() == AppState.query.count() == 0


@pytest.mark.parametrize("mode", ["default", "no_persist", "partial_marker"])
def test_demo_restart_does_not_replace_existing_account(app, factory, mode):
    login(app, "first")
    with app.app_context():
        uid = User.query.filter_by(openid="review-first").one().id
    if mode == "partial_marker":
        with app.app_context():
            db.session.add(AppState(key="demo-store-v1", payload={"domain_migrations": {}},
                                    updated_at=datetime(2026, 1, 1)))
            db.session.commit()
    restarted = factory(seed=True, persist=mode != "no_persist")
    with restarted.app_context():
        user = db.session.get(User, uid)
        assert (user.openid, user.username, DailyRecord.query.filter_by(user_id=uid).count()) == (
            "review-first", "first", 0
        )


def login_admin(app):
    admin = app.test_client()
    auth = data(admin.post(API + "/auth/admin-login", json={
        "username": "review-only", "password": "review-only",
    }))
    admin.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + auth["token"]
    return admin


@pytest.mark.parametrize("registered", [False, True])
def test_announcement_author_is_not_a_patient(app, registered):
    if registered:
        login(app, "first")
    admin = login_admin(app)
    assert admin.get(TODAY).status_code == 403
    result = data(admin.post(API + "/admin/announcements", json={
        "title": "测试公告", "content": "测试内容", "is_published": False,
    }))
    with app.app_context():
        row = db.session.get(Announcement, result["id"])
        if row.created_by is not None:
            assert db.session.get(User, row.created_by).role == "admin"


def test_consent_version_withdrawal_export_and_logout(app):
    a = login(app, "a", consent=False)
    b = login(app, "b")
    assert a.get(TODAY).json["code"] == 40303
    data(a.put(CONSENTS, json=ACCEPT))
    data(a.put(API + "/me/health-profile", json={"age": 51}))
    app.config["PRIVACY_POLICY_VERSION"] = "review-next"
    assert not data(a.get(CONSENTS))["required_complete"]
    assert a.get(TODAY).status_code == 403
    data(a.put(CONSENTS, json=ACCEPT))
    data(b.put(CONSENTS, json=ACCEPT))
    data(a.post(CONSENTS + "/withdraw", json={"confirmation": "撤回授权"}))
    for path in ("/daily-records/today", "/ai/context/today", "/reports/history",
                 "/trends/vitals", "/predictions/vitals", "/alerts"):
        response = a.get(API + path)
        assert (response.status_code, response.json["code"]) == (403, 40303), path
    assert data(a.get(API + "/me/profile"))["health_profile"] is None
    assert data(a.get(API + "/me/data-export"))["data"]["health_profile"]["age"] == 51
    assert data(b.get(TODAY))["vitals"] == {}
    data(a.put(CONSENTS, json=ACCEPT))
    data(a.get(TODAY))
    data(a.post(API + "/auth/logout"))
    assert a.get(TODAY).status_code == 401
    data(b.get(TODAY))


def test_avatar_response_after_withdrawal(app):
    client = login(app, "first")
    data(client.put(API + "/me/health-profile", json={"age": 51}))
    data(client.post(CONSENTS + "/withdraw", json={"confirmation": "撤回授权"}))
    assert data(client.get(API + "/me/profile"))["user"].get("age") is None
    result = data(client.delete(API + "/me/avatar"))
    assert result.get("user", {}).get("age") is None


def test_two_users_cross_beijing_midnight(app, monkeypatch):
    day = "2026-12-31"
    for module in (daily, ai, demo_store):
        monkeypatch.setattr(module, "today_str", lambda: day)
    a, b = login(app, "a"), login(app, "b")
    assert data(b.get(API + "/ai/context/today"))["risk_cards"] == []
    assert data(b.get(API + "/predictions/vitals"))["predictions"] == []
    assert not any(data(b.get(API + "/trends/vitals"))["sample_counts"].values())
    with app.app_context():
        assert DailyRecord.query.count() == 0
    first = data(a.get(TODAY))
    path = API + f"/daily-records/{first['record']['id']}/vitals"
    body = {"fasting_glucose": 8, "measured_at": "2026-12-31T15:59:59Z"}
    assert b.patch(path, json=body).status_code == 404
    data(a.patch(path, json=body))
    data(a.patch(API + f"/daily-tasks/{first['tasks'][0]['id']}", json={"is_done": True}))
    day = "2027-01-01"
    body.update(measured_at="2026-12-31T16:00:00Z", fasting_glucose=5)
    assert a.patch(path, json=body).status_code == 400
    second = data(a.get(TODAY))
    assert not any(t["is_done"] for t in second["tasks"])
    assert not second["vitals"] and not second["alerts"]
    data(a.patch(API + f"/daily-records/{second['record']['id']}/vitals", json=body))
    history = data(a.get(API + "/daily-records?date=2026-12-31"))
    assert history["tasks"][0]["is_done"] and history["vitals"]["fasting_glucose"] == 8
    assert [p["fasting_glucose"] for p in data(a.get(API + "/trends/vitals"))["points"][-2:]] == [8, 5]
    assert data(b.get(API + "/me/data-export"))["counts"]["daily_records"] == 0
    assert not any(data(b.get(API + "/trends/vitals"))["sample_counts"].values())
    assert data(b.get(API + "/alerts")) == []


@pytest.mark.parametrize("code", ["", None])
def test_rejected_login_leaves_audit_event(app, code):
    response = app.test_client().post(API + "/auth/wechat-login", json={"code": code})
    assert response.status_code == 400
    with app.app_context():
        event = UserLoginEvent.query.filter_by(request_id=response.headers["X-Request-ID"]).one_or_none()
        assert event is not None and not event.success and event.user_id is None
        assert User.query.filter_by(role="user").count() == 0


def test_disabled_login_has_no_profile_side_effect(app):
    client = login(app, "first")
    admin = login_admin(app)
    uid = data(client.get(API + "/me/profile"))["user"]["id"]
    path = API + f"/admin/users/{uid}"
    before = data(admin.put(path, json={"status": 0}))
    assert client.get(TODAY).status_code == 403
    denied = app.test_client().post(API + "/auth/wechat-login", json={
        "code": uuid4().hex, "nickname": "changed",
    })
    assert denied.status_code == 403 and denied.json["code"] == 40302
    after = data(admin.get(path))
    assert (after["nickname"], after["login_count"]) == (before["nickname"], before["login_count"])


def test_missing_day_read_and_backfill_do_not_replace_today(app, monkeypatch):
    for module in (daily, demo_store):
        monkeypatch.setattr(module, "today_str", lambda: "2028-03-01")
    client = login(app, "a")
    records = API + "/daily-records"
    template = API + "/daily-task-templates/current"
    data(client.put(template, json={"effective_date": "2028-03-01", "items": [{"task_name": "仅今天"}]}))
    today = data(client.get(TODAY))
    assert client.get(records + "?date=2028-02-29").status_code == 404
    with app.app_context():
        assert DailyRecord.query.count() == 1
    previous = data(client.post(records, json={"date": "2028-02-29"}))
    assert "仅今天" not in [item["task_name"] for item in previous["tasks"]]
    assert data(client.get(TODAY)) == today
    assert data(client.get(template))["items"][0]["task_name"] == "仅今天"


def test_partial_pressure_does_not_invent_zero(app):
    client = login(app, "a")
    rid = data(client.get(TODAY))["record"]["id"]
    path = API + f"/daily-records/{rid}/vitals"
    assert data(client.patch(path, json={"diastolic_pressure": 102}))["systolic_pressure"] is None
    alerts = data(client.get(API + "/alerts"))
    assert alerts and "102" in alerts[0]["description"]
    assert "0/102" not in str(alerts)


def test_unassessed_metric_does_not_claim_stability(app):
    client = login(app, "a")
    rid = data(client.get(TODAY))["record"]["id"]
    measurement = data(client.patch(API + f"/daily-records/{rid}/vitals",
                                    json={"postprandial_glucose": 20}))
    assert "较平稳" not in (measurement.get("advice") or "")


def test_real_first_user_can_match_demo_clock_and_ids(app, monkeypatch):
    # 真实来源由登录和写入路径确定。用显式主键模拟历史序列存在空洞。
    client = login(app, "first")
    stamp = datetime(2026, 10, 3, 8, 20)
    monkeypatch.setattr(demo_store, "today_str", stamp.date().isoformat)
    with app.app_context():
        uid = User.query.filter_by(openid="review-first").one().id
        db.session.add(DailyRecord(id=102, user_id=uid, record_date=stamp.date(),
                                   created_at=stamp, updated_at=stamp))
        db.session.flush()
        db.session.add(VitalRecord(id=301, daily_record_id=102, user_id=uid,
                                   created_at=stamp, measured_at=stamp, systolic_pressure=138))
        db.session.commit()
    assert data(client.get(API + "/daily-records?date=2026-10-03"))["vitals"]["systolic_pressure"] == 138
    assert data(client.get(API + "/trends/vitals"))["points"][-1]["systolic_pressure"] == 138


@pytest.mark.parametrize("label", ["参考范围", "参考区间"])
def test_report_preserves_printed_range(label):
    row, = extract_indicators(f"空腹血糖 7.1 mmol/L {label} 3.9-6.1")
    assert (row["reference_range"], row["status"]) == ("3.9-6.1", "high")


def test_report_does_not_truncate_pressure_digits():
    with pytest.raises(ReportError):
        extract_indicators("血压 121/8000 mmHg")


def test_two_users_report_conversation_and_export(app):
    a, b = login(app, "a"), login(app, "b")
    uid = data(a.get(API + "/me/profile"))["user"]["id"]
    with app.app_context():
        rid = ReportRepository.upload("a.pdf", "pdf", "manual", "2026-01-01", None, uid)["report_id"]
    path = API + f"/reports/{rid}"
    items = {"items": [{"indicator_name": "A专属指标", "value": "9"}]}
    data(a.put(path + "/indicators", json=items))
    assert b.get(path).status_code == b.put(path + "/indicators", json=items).status_code == 404
    assert b.delete(path).status_code == 404
    assert data(a.get(path + "/indicators"))[0]["indicator_name"] == "A专属指标"
    cid = data(a.post(API + "/ai/conversations", json={}))["conversation_id"]
    messages = API + f"/ai/conversations/{cid}/messages"
    assert b.get(messages).status_code == 404
    assert b.post(messages, json={"content": "测试", "cloud_consent": True}).status_code == 404
    assert data(a.get(messages)) == []
    export = data(b.get(API + "/me/data-export"))
    assert all(export["counts"][k] == 0 for k in ("medical_reports", "report_indicators", "ai_conversations"))


def test_rejected_result_is_not_presented_as_fact(app, monkeypatch):
    def check_report(q, facts, history=()):
        assert "待纠正指标" not in str(facts)
        return "已核对", "ok", 10
    monkeypatch.setattr("app.services.coach.cloud", check_report)
    client = login(app, "a")
    uid = data(client.get(API + "/me/profile"))["user"]["id"]
    with app.app_context():
        rid = ReportRepository.upload("test.pdf", "pdf", "manual", "2026-01-01", None, uid)["report_id"]
    data(client.put(API + f"/reports/{rid}/indicators", json={
        "items": [{"indicator_name": "待纠正指标", "value": "123"}],
    }))
    data(login_admin(app).patch(API + f"/admin/reports/{rid}/review", json={"status": "rejected"}))
    assert data(client.get(API + f"/reports/{rid}"))["status"] == "rejected"
    cid = data(client.post(API + "/ai/conversations", json={}))["conversation_id"]
    result = data(client.post(API + f"/ai/conversations/{cid}/messages", json={"content": "报告", "cloud_consent": True, "use_daily_context": True}))
    answer = result["assistant_message"]["content"]
    assert "待纠正指标" not in answer or any(word in answer for word in ("驳回", "拒绝", "rejected"))


def test_explicit_reentry_of_all_demo_fields_survives_restart(app, factory):
    seeded = factory(seed=True)
    seeded.config["WECHAT_MOCK_OPENID"] = "demo-openid"
    client = seeded.test_client()
    token = data(client.post(API + "/auth/wechat-login", json={"code": uuid4().hex}))["token"]
    client.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + token
    data(client.put(CONSENTS, json=ACCEPT))
    current = data(client.get(TODAY))
    saved = current["vitals"]
    fields = ("systolic_pressure", "diastolic_pressure", "fasting_glucose", "postprandial_glucose")
    assert not any(data(client.get(API + "/trends/vitals"))["sample_counts"].values())
    body = {key: saved[key] for key in fields}
    data(client.patch(API + f"/daily-records/{current['record']['id']}/vitals", json=body))
    reopened = factory(seed=True).test_client()
    reopened.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + token
    point = data(reopened.get(API + "/trends/vitals"))["points"][-1]
    assert {key: point[key] for key in fields} == body


def test_invalid_fields_and_masked_profile(app):
    client = login(app, "fields")
    me = API + "/me/profile"
    for bad in ([], True, 100, "invalid", {"age": False}, {"phone": 123}, {"phone": "138****2222"}):
        assert client.put(me, json=bad).status_code == 400
    response = data(client.put(me, json={"phone": "13811112222"}))
    assert response["phone"] == "138****2222"
    assert "13811112222" not in client.get(me).get_data(as_text=True)
    health = API + "/me/health-profile"
    for invalid in (1.5, 10**400, False, -1, "Infinity", "NaN"):
        assert client.put(health, json={"age": invalid}).status_code == 400
    data(client.put(health, json={"height_cm": 180, "weight_kg": 81}))
    assert data(client.get(me))["health_profile"]["bmi"] == 25
    data(client.put(health, json={"height_cm": None}))
    assert data(client.get(me))["health_profile"]["bmi"] is None


def test_avatar_content_and_size_checked_before_replacement(app, tmp_path):
    from io import BytesIO
    from sample_files import sample_png
    app.config["UPLOAD_FOLDER"] = str(tmp_path)
    client = login(app, "avatar")
    path = API + "/me/avatar"
    def upload(content):
        return client.post(path, data={"file": (content, "avatar.png", "application/octet-stream")})
    saved = data(upload(sample_png()))["avatar_url"]
    assert upload(BytesIO(b"not an image")).status_code == 400
    assert upload(BytesIO(b"a" * (2 * 1024**2 + 1))).status_code == 413
    assert data(client.get(API + "/me/profile"))["user"]["avatar_url"] == saved
    assert len(list((tmp_path / "avatars").iterdir())) == 1


def test_admin_logout_revokes_only_current_session(app):
    a, b = login_admin(app), login_admin(app)
    url = API + "/admin/dashboard"
    data(a.get(url))
    data(a.post(API + "/auth/logout"))
    assert a.get(url).status_code == 401
    data(b.get(url))
    from app.models.user import AdminSession
    with app.app_context():
        session = AdminSession.query.one()
        session.expires_at = datetime(2000, 1, 1)
        db.session.commit()
    assert b.get(url).status_code == 401


def test_missing_manual_status_needs_review(app):
    client = login(app, "manual")
    uid = data(client.get(API + "/me/profile"))["user"]["id"]
    with app.app_context():
        rid = ReportRepository.upload("test.pdf", "pdf", "manual", "2026-01-01", None, uid)["report_id"]
    path = API + f"/reports/{rid}"
    saved = data(client.put(path + "/indicators", json={"items":[{"indicator_name":"TC","value":"3"}]}))
    assert saved[0]["status"] == "unknown"
    assert client.patch(path, json={"action":"confirm"}).status_code == 409
    admin = login_admin(app)
    assert admin.patch(API + f"/admin/reports/{rid}/review", json={"status":"completed"}).status_code == 409
    assert data(client.get(path))["status"] == "review_pending"
