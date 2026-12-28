from test_reports import client, upload, pdf
from datetime import datetime, timedelta
from app.extensions import db
from app.models import MedicalReport, ReportJob
from app.repositories import ReportRepository
from app.api.reports import resources
from app.services.report_files import coverage_note


def test_background_and_recovery(client, monkeypatch):
    url = upload(client, pdf("GLU 7.32 mmol/L 3.9-6.1"), "sample.pdf")
    jobs = []
    monkeypatch.setattr(resources._pool, "submit", lambda *args: jobs.append(args))
    response = client.post(url + "/recognize?background=1")
    assert response.json["data"]["status"] == "recognizing"
    assert client.post(url + "/recognize?background=1").status_code == 409
    with client.application.app_context():
        job = ReportJob.query.one()
        job.started_at = datetime.now() - timedelta(minutes=6)
        db.session.commit()
    assert client.get(url + "/progress").json["data"]["status"] == "failed"
    assert client.post(url + "/recognize?background=1").status_code == 200
    for fn, *args in jobs:
        fn(*args)
    assert client.get(url).json["data"]["status"] == "review_pending"
    assert len(client.get(url + "/indicators").json["data"]) == 1
    assert "未提取" in coverage_note("GLU 7.32 mmol/L 3.9-6.1\n尿蛋白 阳性")


def test_grade(client):
    path = "/api/v1/fitness/workouts"
    data = dict(
        name="坡度步行",
        weight_kg=70,
        exercises=[],
        date="2025-01-05",
        intensity="walk",
        duration_min=30,
        distance_km=2.4,
        grade_pct=5,
        heart_rate=120,
    )
    result = client.post(path, json=data).json["data"]
    assert result["met"] == 5.3 and result["speed_kmh"] == 4.8
    assert result["heart_rate"] == 120
    assert client.post(path, json=dict(data, distance_km=8)).status_code == 400


def test_upgrade_downgrade(monkeypatch):
    from pathlib import Path
    from sqlalchemy import inspect
    from flask_migrate import upgrade, downgrade
    from app import create_app
    from test_admin_food_values import FoodConfig

    class Migration(FoodConfig):
        AUTO_CREATE_TABLES = False

    directory = str(Path(__file__).resolve().parents[1] / "migrations")
    monkeypatch.setattr("logging.config.fileConfig", lambda *a, **kw: None)
    with create_app(Migration).app_context():
        upgrade(directory, revision="f30000000001")
        upgrade(directory, revision="head")
        expected = {"report_jobs", "body_details", "meal_templates"}
        assert expected <= set(inspect(db.engine).get_table_names())
        assert "grade_pct" in {
            c["name"] for c in inspect(db.engine).get_columns("workouts")
        }
        downgrade(directory, revision="f30000000001")
        assert not expected.intersection(inspect(db.engine).get_table_names())
        assert "grade_pct" not in {
            c["name"] for c in inspect(db.engine).get_columns("workouts")
        }


def test_deepseek_protocol(client, monkeypatch):
    import json
    from app.services import coach

    seen = {}

    class Response:
        status = 200
        text = "150 克对应 195 千卡"

        def read(self, n):
            return json.dumps(
                {
                    "choices": [
                        {"finish_reason": "stop", "message": {"content": self.text}}
                    ]
                }
            ).encode()

    class Connection:
        def __init__(self, host, timeout):
            assert host == "api.deepseek.com"

        def request(self, method, path, body, headers):
            assert method == "POST" and path == "/chat/completions"
            seen.update(json.loads(body))

        def getresponse(self):
            return Response()

        def close(self):
            pass

    monkeypatch.setattr(coach, "HTTPSConnection", Connection)
    client.application.config.update(DEEPSEEK_API_KEY="test-placeholder")
    with client.application.app_context():

        def run():
            return coach.coach(1, "150克米饭热量", False, None, True)

        assert run()["mode"] == "deepseek" and seen["thinking"] == {"type": "disabled"}
        Response.text = "150 克对应 195 千卡，折合每 100 克 130 千卡。"
        assert run()["mode"] == "deepseek"
        Response.text = "预计 350 千卡"
        assert run()["provider_status"] == "unverified_number"
        Response.status = 429
        assert run()["provider_status"] == "http_429"


def test_paired():
    from app.api.monitoring.review import paired
    from datetime import date
    import json
    from types import SimpleNamespace

    rows = {
        date(2025, 1, i): [
            SimpleNamespace(
                food_text=json.dumps([dict(name="a", amount="100g", carbs_g=i)])
            )
        ]
        for i in range(1, 7)
    }
    fasting = {date(2025, 1, i + 1).isoformat(): [i, i + 1] for i in range(1, 7)}
    result = paired(rows, fasting)
    assert result["count"] == 6 and result["lower"] == 2.5 and result["upper"] == 5.5


def test_custom_window(client):
    from app.services.coach import query
    from app.api.fitness.resources import today

    with client.application.app_context():
        r = query(1, "最近90天训练情况", True, None)
        assert (today() - timedelta(days=89)).isoformat() in r["content"]
        assert "请查询" in query(1, "近91天周报", True, None)["content"]
