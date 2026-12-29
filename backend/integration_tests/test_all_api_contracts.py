from __future__ import annotations

import sys
from datetime import date, timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sample_files import sample_pdf, sample_png
from app import create_app  # noqa: E402
from app.config import Config  # noqa: E402
from app.services.demo_store import store  # noqa: E402


def ok(response, expected_status=200):
    payload = response.get_json()
    assert response.status_code == expected_status, payload
    assert payload["code"] == 0, payload
    return payload["data"]


@pytest.fixture()
def api_client(tmp_path):
    store.domain_migrations = {}

    class IntegrationConfig(Config):
        SQLALCHEMY_DATABASE_URI = f"sqlite:///{(tmp_path / 'three-high-integration.db').as_posix()}"
        UPLOAD_FOLDER = str(tmp_path / "uploads")
        SECRET_KEY = "integration-test-secret-key-change-me-123456"
        AUTO_CREATE_TABLES = True
        DEEPSEEK_API_KEY = ""
        PERSIST_DEMO_STATE = False
        DOMAIN_REPOSITORIES_ENABLED = True
        AUTH_REQUIRED = True
        TOKEN_VERSION_REQUIRED = False
        HEALTH_CONSENT_REQUIRED = False
        RATELIMIT_STORAGE_URI = "memory://"
        RATELIMIT_DEFAULT = "10000 per minute"
        WECHAT_LOGIN_RATE_LIMIT = "10000 per minute"
        ADMIN_LOGIN_RATE_LIMIT = "10000 per minute"
        WECHAT_LOGIN_MODE = "mock"
        WECHAT_MOCK_OPENID = "demo-openid"

    app = create_app(IntegrationConfig)
    app.config.update(TESTING=True)
    from flask import request

    seen = set()

    @app.after_request
    def record_coverage(response):
        if request.url_rule and 200 <= response.status_code < 300:
            seen.add((request.method, request.url_rule.rule))
        return response

    yield app.test_client()
    expected = {
        (method, rule.rule)
        for rule in app.url_map.iter_rules()
        if rule.rule.startswith("/api/v1/")
        for method in rule.methods - {"OPTIONS", "HEAD"}
    }
    assert seen == expected, f"Uncovered: {sorted(expected - seen)}"
    print(f"API coverage: {len(seen)} / {len(expected)} method-path pairs")


@pytest.fixture()
def user_headers(api_client):
    data = ok(
        api_client.post(
            "/api/v1/auth/wechat-login",
            json={
                "code": "integration-code",
                "nickname": "集成测试用户",
            },
        )
    )
    return {"Authorization": f"Bearer {data['token']}"}


@pytest.fixture()
def admin_headers(api_client):
    data = ok(
        api_client.post(
            "/api/v1/auth/admin-login",
            json={
                "username": "admin",
                "password": "admin123",
            },
        )
    )
    return {"Authorization": f"Bearer {data['token']}"}


def test_every_registered_api_endpoint_and_demo_rag(api_client, user_headers, admin_headers, monkeypatch):
    monkeypatch.setattr("app.services.coach.cloud", lambda *args: ("测试回答", "ok", 10))
    from app.services.demo_store import today_str

    today = today_str()
    new_record_date = (date.fromisoformat(today) - timedelta(days=2)).isoformat()

    health = ok(api_client.get("/api/v1/health"))
    assert health["status"] == "ready"

    today_payload = ok(api_client.get("/api/v1/daily-records/today", headers=user_headers))
    record_id = today_payload["record"]["id"]
    task_id = today_payload["tasks"][0]["id"]
    alert_id = today_payload["alerts"][0]["id"]

    ok(api_client.get(f"/api/v1/daily-records?date={today}", headers=user_headers))
    ok(
        api_client.post(
            "/api/v1/daily-records", json={"date": new_record_date}, headers=user_headers
        ),
        201,
    )
    ok(api_client.get(f"/api/v1/daily-records/calendar?month={today[:7]}", headers=user_headers))
    ok(
        api_client.patch(
            f"/api/v1/daily-records/{record_id}",
            json={
                "note": "接口联调备注",
                "mood": "平稳",
            },
            headers=user_headers,
        )
    )
    ok(
        api_client.patch(
            f"/api/v1/daily-records/{record_id}/vitals",
            json={
                "systolic_pressure": 139,
                "diastolic_pressure": 86,
                "fasting_glucose": 6.9,
                "postprandial_glucose": 8.5,
                "weight_kg": 73.8,
            },
            headers=user_headers,
        )
    )
    ok(api_client.get(f"/api/v1/daily-records/{record_id}/tasks", headers=user_headers))
    ok(
        api_client.patch(
            f"/api/v1/daily-tasks/{task_id}", json={"is_done": False}, headers=user_headers
        )
    )
    ok(
        api_client.post(
            f"/api/v1/daily-records/{record_id}/tasks/generate",
            json={"date": today},
            headers=user_headers,
        )
    )
    ok(api_client.get(f"/api/v1/daily-task-templates/current?date={today}", headers=user_headers))
    ok(
        api_client.put(
            "/api/v1/daily-task-templates/current",
            json={
                "effective_date": today,
                "items": [
                    {"task_name": "晨间血压", "sort_order": 1},
                    {"task_name": "空腹血糖", "sort_order": 2},
                    {"task_name": "晚间复测", "sort_order": 3},
                ],
            },
            headers=user_headers,
        )
    )

    resolved = ok(api_client.post("/api/v1/nutrition/resolve",
                                  json={"name":"米饭","amount":"一碗","fat":0},headers=user_headers))
    assert resolved["food"]["calories"] == 195 and resolved["food"]["fat"] == 0
    assert resolved["food"]["salt"] == 0.0038
    meals = ok(api_client.get(f"/api/v1/daily-records/{record_id}/meals", headers=user_headers))
    assert "summary" in meals
    new_meal = ok(
        api_client.post(
            f"/api/v1/daily-records/{record_id}/meals",
            json={
                "meal_type": "dinner",
                "meal_name": "晚餐",
                "foods": [
                    {
                        "name": "糙米饭",
                        "amount": "半碗",
                        "calories": 120,
                        "sugar": 1.1,
                        "fat": 0.8,
                        "salt": 0.1,
                    },
                    {"name": "米饭", "amount": "一碗", "fat": 0},
                ],
            },
            headers=user_headers,
        )
    )
    meal_id = new_meal["id"]
    assert new_meal["foods"][1] == resolved["food"]
    snapshot = ok(api_client.get(f"/api/v1/daily-records/{record_id}/meals", headers=user_headers))
    assert next(m for m in snapshot["meals"] if m["id"] == meal_id)["foods"] == new_meal["foods"]
    ok(
        api_client.put(
            f"/api/v1/meals/{meal_id}",
            json={
                "meal_type": "dinner",
                "meal_name": "晚餐",
                "foods": [
                    {
                        "name": "清炒西兰花",
                        "amount": "1份",
                        "calories": 90,
                        "sugar": 2.6,
                        "fat": 4.5,
                        "salt": 0.7,
                    }
                ],
            },
            headers=user_headers,
        )
    )
    ok(api_client.delete(f"/api/v1/meals/{meal_id}", headers=user_headers))

    exercise = {
        "name": "高位下拉",
        "mode": "per_side",
        "equipment": "双侧独立器械",
        "sets": [{"weight_kg": 40, "reps": 8, "rest_seconds": 90, "rpe": 8} for _ in range(4)],
    }
    fit = "/api/v1/fitness"
    body = {"date": today, "height_cm": 180, "weight_kg": 80, "waist_cm": 86, "body_fat_pct": 20}
    ok(api_client.put(fit + "/measurements", json=body, headers=user_headers))
    ok(
        api_client.put(
            fit + "/goal",
            json={
                "start_kg": 85,
                "target_kg": 70,
                "target_date": (date.fromisoformat(today) + timedelta(days=90)).isoformat(),
            },
            headers=user_headers,
        )
    )
    plan = {"items": [{"weekday": 2, "name": "背部", "exercises": [exercise]}]}
    ok(api_client.put(fit + "/plans", json=plan, headers=user_headers))
    assert ok(api_client.get(fit + "/plans", headers=user_headers))["items"][0]["name"] == "背部"
    workout = {
        "date": today,
        "name": "练背",
        "weight_kg": 80,
        "intensity": "general",
        "duration_min": 60,
        "exercises": [exercise],
    }
    created = ok(api_client.post(fit + "/workouts", json=workout, headers=user_headers), 201)
    assert (
        created["volume_kg"] == 2560
        and created["active_kcal"] == 200
        and created["gross_kcal"] == 280
    )
    ref = fit + "/workouts/" + str(created["id"])
    workout["exercises"][0]["sets"][-1]["reps"] = 6
    assert ok(api_client.put(ref, json=workout, headers=user_headers))["volume_kg"] == 2400
    assert (
        ok(api_client.get(fit + "/workouts?exercise=高位下拉", headers=user_headers))["total"] == 1
    )
    ok(
        api_client.put(
            fit + "/energy",
            json={"date": today, "baseline_kcal": 2050, "complete": False},
            headers=user_headers,
        )
    )
    overview = ok(api_client.get(fit + "/overview", headers=user_headers))
    assert overview["energy"]["active_kcal"] == 200 and overview["energy"]["deficit_kcal"] is None
    assert overview["goal"]["progress_pct"] == 33.3
    assert overview["measurements"][-1]["weight_kg"] == 80
    mon = "/api/v1/monitoring"
    values = {
        "date": today,
        "time": "07:40",
        "context": "lab",
        "tc": 4.72,
        "tg": 1.11,
        "ldl": 2.56,
        "hdl": 1.14,
    }
    reading = ok(api_client.post(mon, json=values, headers=user_headers), 201)
    item = mon + "/" + str(reading["id"])
    ok(api_client.put(item, json=dict(values, tg=1.15), headers=user_headers))
    result = ok(api_client.get(mon + "?days=1&context=lab", headers=user_headers))
    assert any(x["id"] == reading["id"] and x["tg"] == 1.15 for x in result["entries"])
    exported = ok(api_client.get("/api/v1/me/data-export", headers=user_headers))
    assert all(
        exported["counts"][k]
        for k in (
            "workouts",
            "body_measurements",
            "weight_goals",
            "energy_logs",
            "health_readings",
            "workout_plans",
        )
    )
    ok(api_client.delete(item, headers=user_headers))
    ok(api_client.delete(ref, headers=user_headers))
    ok(api_client.delete(fit + "/measurements/" + today, headers=user_headers))
    ok(api_client.delete(fit + "/goal", headers=user_headers))

    ok(api_client.get("/api/v1/trends/vitals?range=7d", headers=user_headers))
    prediction = ok(api_client.get("/api/v1/predictions/vitals?days=7", headers=user_headers))
    assert prediction["days"] == 7
    comparison = ok(api_client.get("/api/v1/predictions/compare",headers=user_headers))
    assert comparison["status"] in ("insufficient","ok")
    opt="/api/v1/nutrition/optimize"
    assert len(ok(api_client.get(opt,headers=user_headers)))>=3
    plan=ok(api_client.post(opt,headers=user_headers,json={
        "foods":["169757","171077","170379"],"calories":520,"protein_g":30,"salt":1}))
    assert plan["summary"]["protein_g"]>=30 and len(plan["foods"])==3
    ok(api_client.get(f"/api/v1/alerts?date={today}", headers=user_headers))
    ok(api_client.patch(f"/api/v1/alerts/{alert_id}/read", headers=user_headers))

    report_upload = ok(
        api_client.post(
            "/api/v1/reports/upload",
            data={
                "source": "pdf",
                "report_date": today,
                "file": (sample_pdf(), "integration-report.pdf"),
            },
            headers=user_headers,
            content_type="multipart/form-data",
        )
    )
    assert ok(api_client.get("/api/v1/daily-records/summary?date="+today,headers=user_headers))["events"]
    prog="/api/v1/fitness/progress"
    photo="/api/v1/fitness/photo"
    ok(api_client.put(prog,json={"hip":91},headers=user_headers))
    ok(api_client.get(prog,headers=user_headers))
    from PIL import Image
    from io import BytesIO
    image=BytesIO()
    Image.new("RGB",(40,40)).save(image,"PNG")
    ok(api_client.post(photo,data={"file":(BytesIO(image.getvalue()),"test.png")},headers=user_headers))
    assert api_client.get(photo,headers=user_headers).mimetype=="image/jpeg"
    ok(api_client.delete(photo,headers=user_headers))
    from PIL import ImageDraw,ImageFont
    label=Image.new("RGB",(1050,500),"white")
    ImageDraw.Draw(label).multiline_text((40,40),"Per 100g\nProtein 5g\nFat 12g\nSodium 400mg",font=ImageFont.load_default(size=60),fill="black",spacing=30)
    img=BytesIO()
    label.save(img,"PNG")
    n="/api/v1/nutrition/"
    ok(api_client.post(n+"label",data={"file":(BytesIO(img.getvalue()),"label.png")},headers=user_headers))
    ok(api_client.post(n+"parse",json={"text":"两个鸡蛋"},headers=user_headers))
    key=ok(api_client.post(n+"templates",json={"name":"午饭","foods":[{"name":"米饭","amount":"150g"}]},headers=user_headers))["id"]
    ok(api_client.get(n+"templates",headers=user_headers))
    ok(api_client.delete(n+"templates?id="+str(key),headers=user_headers))
    ok(api_client.get("/api/v1/monitoring/review",headers=user_headers))
    report_id = report_upload["report_id"]
    assert api_client.get(f"/api/v1/reports/{report_id}/original", headers=user_headers).data.startswith(b"%PDF")
    ok(api_client.post(f"/api/v1/reports/{report_id}/recognize", headers=user_headers))
    progress = {}
    for _ in range(3):
        progress = ok(api_client.get(f"/api/v1/reports/{report_id}/progress", headers=user_headers))
    assert progress["progress"] == 100
    ok(api_client.get("/api/v1/reports/history?page=1&page_size=10", headers=user_headers))
    ok(api_client.get(f"/api/v1/reports/{report_id}", headers=user_headers))
    indicators = ok(api_client.get(f"/api/v1/reports/{report_id}/indicators", headers=user_headers))
    assert indicators
    ok(
        api_client.put(
            f"/api/v1/reports/{report_id}/indicators",
            json={
                "items": [
                    {
                        "indicator_name": "空腹血糖",
                        "indicator_code": "GLU",
                        "value": "6.9",
                        "unit": "mmol/L",
                        "reference_range": "3.9-6.1",
                        "status": "high",
                        "risk_level": "medium",
                    }
                ]
            },
            headers=user_headers,
        )
    )
    ok(
        api_client.patch(
            f"/api/v1/reports/{report_id}",
            json={
                "action": "confirm",
                "review_note": "测试确认",
            },
            headers=user_headers,
        )
    )

    quick_questions = ok(api_client.get("/api/v1/ai/quick-questions", headers=user_headers))
    assert quick_questions
    ok(api_client.get(f"/api/v1/ai/context/today?date={today}", headers=user_headers))
    conversation = ok(
        api_client.post(
            "/api/v1/ai/conversations",
            json={
                "title": "RAG联调",
                "source": "daily_record",
                "related_date": today,
            },
            headers=user_headers,
        )
    )
    conversation_id = conversation["conversation_id"]
    ai_reply = ok(
        api_client.post(
            f"/api/v1/ai/conversations/{conversation_id}/messages",
            json={
                "content": "今天血压是多少", "cloud_consent": True,
                "use_daily_context": True,
                "related_date": today,
            },
            headers=user_headers,
        )
    )
    retrieval = ai_reply["retrieval"]
    assert retrieval["mode"] == "deepseek" and ai_reply["provider_status"] == "ok"
    assert ai_reply["assistant_message"]["content"] == "测试回答"
    ok(api_client.get("/api/v1/ai/conversations?page=1&page_size=20", headers=user_headers))
    messages = ok(
        api_client.get(f"/api/v1/ai/conversations/{conversation_id}/messages", headers=user_headers)
    )
    assert len(messages) == 2
    path = f"/api/v1/ai/conversations/{conversation_id}/messages"
    assert api_client.post(path, headers=user_headers, json={
        "content":"血压", "retrieval_mode":"bad"
    }).status_code == 400
    follow_up = ok(api_client.post(path, headers=user_headers, json={
        "content":"我今天的血压", "retrieval_mode":"relevant", "related_date":today,
        "cloud_consent":True, "use_daily_context":True
    }))
    assert follow_up["retrieval"]["mode"] == "deepseek"
    assert follow_up["assistant_message"]["content"]
    assert len(ok(api_client.get(path,headers=user_headers)))==4
    ok(api_client.delete(f"/api/v1/ai/conversations/{conversation_id}", headers=user_headers))

    profile = ok(api_client.get("/api/v1/me/profile", headers=user_headers))
    assert "user" in profile and "health_profile" in profile
    ok(
        api_client.put(
            "/api/v1/me/profile",
            json={
                "nickname": "集成测试用户",
                "age": 57,
                "phone": "13812340926",
                "avatar_url": "",
            },
            headers=user_headers,
        )
    )
    avatar = ok(
        api_client.post(
            "/api/v1/me/avatar",
            data={
                "file": (sample_png(), "avatar.png"),
            },
            headers=user_headers,
            content_type="multipart/form-data",
        )
    )
    avatar_filename = avatar["avatar_url"].rsplit("/", 1)[-1]
    assert api_client.get(f"/api/v1/me/avatar/files/{avatar_filename}").status_code == 200
    ok(api_client.delete("/api/v1/me/avatar", headers=user_headers))
    ok(
        api_client.put(
            "/api/v1/me/health-profile",
            json={
                "gender": "男",
                "age": 57,
                "height_cm": 172,
                "weight_kg": 73.5,
                "medical_history": "轻度脂肪肝",
                "chronic_types": ["hypertension", "diabetes"],
                "medication": "二甲双胍、氨氯地平",
            },
            headers=user_headers,
        )
    )
    ok(api_client.get("/api/v1/me/settings", headers=user_headers))
    ok(
        api_client.put(
            "/api/v1/me/settings",
            json={
                "alert_push_enabled": True,
                "daily_record_reminder_enabled": True,
                "daily_record_reminder_time": "20:30",
            },
            headers=user_headers,
        )
    )
    ok(api_client.get("/api/v1/me/consents", headers=user_headers))
    ok(
        api_client.put(
            "/api/v1/me/consents",
            json={
                "privacy_policy_accepted": True,
                "user_agreement_accepted": True,
                "health_data_consent": True,
            },
            headers=user_headers,
        )
    )
    ok(
        api_client.post(
            "/api/v1/me/consents/withdraw", json={"confirmation": "撤回授权"}, headers=user_headers
        )
    )
    export = ok(api_client.get("/api/v1/me/data-export", headers=user_headers))
    assert export["counts"]["account"] == 1
    ok(
        api_client.put(
            "/api/v1/me/consents",
            json={
                "privacy_policy_accepted": True,
                "user_agreement_accepted": True,
                "health_data_consent": True,
            },
            headers=user_headers,
        )
    )

    ok(api_client.get("/api/v1/admin/dashboard", headers=admin_headers))
    ok(api_client.get("/api/v1/admin/users?page=1&page_size=20", headers=admin_headers))
    ok(api_client.get("/api/v1/admin/users/1", headers=admin_headers))
    ok(
        api_client.put(
            "/api/v1/admin/users/1",
            json={
                "nickname": "集成测试用户",
                "phone": "13812340926",
                "gender": "男",
                "age": 57,
                "height_cm": 172,
                "weight_kg": 73.5,
                "chronic_types": ["hypertension", "diabetes"],
                "medical_history": "轻度脂肪肝",
                "medication": "二甲双胍、氨氯地平",
            },
            headers=admin_headers,
        )
    )
    ok(api_client.get("/api/v1/admin/reports?status=completed", headers=admin_headers))
    reviewed_id = ok(
        api_client.post(
            "/api/v1/reports/upload",
            data={"file": (sample_pdf(), "independent.pdf")},
            headers=user_headers,
        )
    )["report_id"]
    ok(api_client.post(f"/api/v1/reports/{reviewed_id}/recognize", headers=user_headers))
    ok(
        api_client.patch(
            f"/api/v1/admin/reports/{reviewed_id}/review",
            json={
                "status": "review_pending",
                "review_note": "管理员复核测试",
            },
            headers=admin_headers,
        )
    )
    ok(
        api_client.patch(
            "/api/v1/admin/reports/batch-review",
            json={
                "ids": [reviewed_id],
                "status": "completed",
                "review_note": "批量复核测试",
            },
            headers=admin_headers,
        )
    )

    ok(api_client.get("/api/v1/admin/foods?page=1&page_size=20", headers=admin_headers))
    food_one = ok(
        api_client.post(
            "/api/v1/admin/foods",
            json={
                "name": "接口测试食物A",
                "category": "测试",
                "unit": "100g",
                "calories": 88,
                "sugar": 1,
                "fat": 2,
                "salt": 0.1,
            },
            headers=admin_headers,
        )
    )
    food_two = ok(
        api_client.post(
            "/api/v1/admin/foods",
            json={
                "name": "接口测试食物B",
                "category": "测试",
                "unit": "100g",
                "calories": 99,
                "sugar": 2,
                "fat": 3,
                "salt": 0.2,
            },
            headers=admin_headers,
        )
    )
    ok(
        api_client.put(
            f"/api/v1/admin/foods/{food_one['id']}",
            json={
                "name": "接口测试食物A-更新",
                "category": "测试",
                "unit": "100g",
                "calories": 90,
                "sugar": 1,
                "fat": 2,
                "salt": 0.1,
            },
            headers=admin_headers,
        )
    )
    ok(
        api_client.post(
            "/api/v1/admin/foods/batch-delete",
            json={"ids": [food_two["id"]]},
            headers=admin_headers,
        )
    )
    ok(api_client.delete(f"/api/v1/admin/foods/{food_one['id']}", headers=admin_headers))

    ok(api_client.get("/api/v1/admin/announcements?page=1&page_size=20", headers=admin_headers))
    announcement_one = ok(
        api_client.post(
            "/api/v1/admin/announcements",
            json={
                "title": "接口测试公告A",
                "content": "公告内容",
                "is_published": False,
            },
            headers=admin_headers,
        )
    )
    announcement_two = ok(
        api_client.post(
            "/api/v1/admin/announcements",
            json={
                "title": "接口测试公告B",
                "content": "公告内容",
                "is_published": False,
            },
            headers=admin_headers,
        )
    )
    ok(
        api_client.put(
            f"/api/v1/admin/announcements/{announcement_one['id']}",
            json={
                "title": "接口测试公告A-更新",
                "content": "公告内容更新",
                "is_published": True,
            },
            headers=admin_headers,
        )
    )
    ok(
        api_client.patch(
            "/api/v1/admin/announcements/batch-publish",
            json={
                "ids": [announcement_two["id"]],
                "is_published": True,
            },
            headers=admin_headers,
        )
    )
    ok(
        api_client.delete(
            f"/api/v1/admin/announcements/{announcement_one['id']}", headers=admin_headers
        )
    )

    ok(api_client.delete(f"/api/v1/reports/{report_id}", headers=user_headers))
    ok(api_client.post("/api/v1/auth/logout", headers=user_headers))
    # Disposable fixture account only. No external server configuration.
    fresh=ok(api_client.post("/api/v1/auth/wechat-login",json={"code":"integration-code"}))
    closed={"Authorization":"Bearer "+fresh["token"]}
    ok(api_client.delete("/api/v1/me/account",headers=closed,json={"confirmation":"永久注销"}))
    assert api_client.get("/api/v1/me/profile",headers=closed).status_code in (401,403)
