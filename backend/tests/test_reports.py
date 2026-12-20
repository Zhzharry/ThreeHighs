"""Report contract tests using only in-memory SQLite and temporary uploads."""

from datetime import datetime
from io import BytesIO
from pathlib import Path

import pytest
from itsdangerous import URLSafeTimedSerializer

from app import create_app
from app.config import Config
from app.extensions import db
from app.models import MedicalReport, User
from app.services import report_files
from app.services.demo_store import DemoStore
from app.services.report_indicators import extract_indicators

BASE = "/api/v1/reports"
ITEMS = {"items": [{"indicator_name": "空腹血糖", "value": "5.41", "unit": "mmol/L", "status": "normal"}]}


@pytest.fixture
def client(tmp_path):
    class TestConfig(Config):
        APP_ENV = "testing"
        TESTING = AUTH_REQUIRED = AUTO_CREATE_TABLES = True
        SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        SQLALCHEMY_ENGINE_OPTIONS = {}
        SECRET_KEY = "report-test"
        ADMIN_USERNAME = ADMIN_PASSWORD = "admin-review-test"
        ADMIN_PASSWORD_HASH = ""
        RATELIMIT_ENABLED = HEALTH_CONSENT_REQUIRED = False
        RATELIMIT_STORAGE_URI = "memory://"
        PERSIST_DEMO_STATE = DOMAIN_REPOSITORIES_ENABLED = SEED_DEMO = False
        UPLOAD_FOLDER = str(tmp_path / "uploads")

    app = create_app(TestConfig)
    with app.app_context():
        now = datetime.now()
        for uid in (1, 2):
            db.session.add(User(id=uid, username=f"user{uid}", created_at=now, updated_at=now))
        db.session.commit()
    c = app.test_client()
    c.environ_base["HTTP_AUTHORIZATION"] = auth(1)
    return c


def auth(uid, role="user"):
    token = URLSafeTimedSerializer("report-test", salt="wechat-login").dumps(
        {"role": role, "user_id": uid, "token_version": 1})
    return "Bearer " + token


def png(text=None):
    image = pytest.importorskip("PIL.Image").new("RGB", (910, 190), "white")
    if text:
        from PIL import ImageDraw, ImageFont
        try:
            font = ImageFont.truetype("arial.ttf", 72)
        except OSError:
            font = ImageFont.load_default(size=72)
        ImageDraw.Draw(image).text((30, 30), text, font=font, fill="black")
    buf = BytesIO()
    image.save(buf, "PNG")
    return buf.getvalue()


def pdf(text):
    pytest.importorskip("pypdf")
    canvas = pytest.importorskip("reportlab.pdfgen.canvas")
    buf = BytesIO()
    doc = canvas.Canvas(buf)
    doc.drawString(72, 700, text)
    doc.showPage()
    doc.save()
    return buf.getvalue()


def upload(client, data=None, name="报告.png"):
    res = client.post(BASE + "/upload", data={"file": (BytesIO(data or png()), name)})
    assert res.status_code == 200, res.json
    assert res.json["data"]["status"] == "uploaded"
    return BASE + "/" + str(res.json["data"]["report_id"])


def test_real_pdf_state_and_cleanup(client, tmp_path):
    url = upload(client, pdf("GLU 7.32 mmol/L 3.9-6.1 TC 4.31 mmol/L <5.2"), "报告.pdf")
    assert client.patch(url, json={"action": "confirm"}).status_code == 409
    res = client.post(url + "/recognize").json["data"]
    assert res["status"] == "review_pending" and res["progress"] == 100
    for _ in range(3):
        assert client.get(url + "/progress").json["data"] == res
    rows = client.get(url + "/indicators").json["data"]
    assert [(r["value"], r["status"]) for r in rows] == [("7.32", "high"), ("4.31", "normal")]
    assert client.get(url).json["data"]["confidence"] is None
    assert client.post(url + "/recognize").status_code == 409
    assert client.put(url + "/indicators", json=ITEMS).status_code == 200
    assert client.patch(url, json={"action": "confirm"}).json["data"]["status"] == "completed"
    assert client.post(url + "/recognize").status_code == 409
    assert client.put(url + "/indicators", json=ITEMS).status_code == 409
    assert client.delete(url).status_code == 200
    assert not list((tmp_path / "uploads").iterdir())
    assert client.get(url).status_code == 404


def test_real_ocr(client):
    pytest.importorskip("rapidocr_onnxruntime")
    url = upload(client, png("GLU 7.32 mmol/L"))
    res = client.post(url + "/recognize").json["data"]
    assert res["status"] == "review_pending", res
    assert client.get(url + "/indicators").json["data"][0]["value"] == "7.32"
    assert 0 < client.get(url).json["data"]["confidence"] <= 1


def test_missing_plugin_and_manual(client, monkeypatch):
    def missing():
        raise ImportError

    monkeypatch.setattr(report_files, "_engine", missing)
    url = upload(client)
    for _ in range(2):
        result = client.post(url + "/recognize").json["data"]
        assert result["status"] == "failed" and "rapidocr" in result["message"]
        assert client.get(url + "/indicators").json["data"] == []
    for body in ([1], {"items": [None]}, {"items": [{"indicator_name": "TC", "value": "NaN"}]}):
        assert client.put(url + "/indicators", json=body).status_code == 400
    assert client.put(url + "/indicators", json=ITEMS).status_code == 200
    assert client.get(url + "/progress").json["data"]["progress"] == 100


@pytest.mark.parametrize("text", ["", "GLU 3.9-6.1", "report without results"])
def test_no_results(client, text):
    url = upload(client, pdf(text), "a.pdf")
    assert client.post(url + "/recognize").json["data"]["status"] == "failed"
    assert client.get(url + "/indicators").json["data"] == []


def test_invalid_upload_and_rollback(client, tmp_path, monkeypatch):
    for data, name in [(b"", "x.png"), (b"%PDF-1.4\n%%EOF", "x.pdf"), (png(), "x.jpg")]:
        assert client.post(BASE + "/upload", data={"file": (BytesIO(data), name)}).status_code == 400
    assert client.post(BASE + "/upload", data={"file": (BytesIO(png()), "x.png"),
                                              "report_date": "2026-02-30"}).status_code == 400

    def fail_upload(**kwargs):
        raise RuntimeError

    monkeypatch.setattr(DemoStore, "upload_report", staticmethod(fail_upload))
    assert client.post(BASE + "/upload", data={"file": (BytesIO(png()), "x.png")}).status_code == 500
    assert not list((tmp_path / "uploads").glob("*"))


def test_isolation(client):
    url = upload(client)
    other = {"Authorization": auth(2)}
    assert client.get(BASE + "/history", headers=other).json["data"]["total"] == 0
    for method, suffix, body in [("GET", "", None), ("GET", "/indicators", None),
                                 ("PUT", "/indicators", ITEMS), ("POST", "/recognize", None),
                                 ("GET", "/progress", None), ("PATCH", "", {"action": "confirm"}),
                                 ("DELETE", "", None)]:
        assert client.open(url + suffix, method=method, json=body, headers=other).status_code == 404
    assert client.get(url, headers={"Authorization": auth(1, "admin")}).status_code == 403
    assert client.get(url).json["data"]["status"] == "uploaded"


def test_path_escape(client, tmp_path):
    url = upload(client)
    with client.application.app_context():
        row = MedicalReport.query.one()
        path = Path(row.file_url)
        outside = tmp_path / path.name
        outside.write_bytes(png())
        row.file_url = str(outside)
        db.session.commit()
    assert client.post(url + "/recognize").json["data"]["status"] == "failed"
    assert client.delete(url).status_code == 200
    assert outside.exists()


def test_chinese_codes():
    items = extract_indicators("空腹血糖（GLU） 7.1 ↑ mmol/L\n血压 124/81 mmHg\n甘油三酯 1.25 mmol/L")
    assert [i["value"] for i in items] == ["7.1", "124", "81", "1.25"]


def test_admin_review_requires_pending(client):
    url = upload(client)
    review = url.replace("/reports/", "/admin/reports/") + "/review"
    account = {"username": "admin-review-test", "password": "admin-review-test"}
    token = client.post("/api/v1/auth/admin-login", json=account).json["data"]["token"]
    admin = {"Authorization": "Bearer " + token}
    assert client.patch(review, headers=admin, json={"status": "completed"}).status_code == 409
    assert client.put(url + "/indicators", json=ITEMS).status_code == 200
    invalid = {"status": "completed", "indicators": [None]}
    assert client.patch(review, headers=admin, json=invalid).status_code == 400
    assert client.patch(review, headers=admin, json={"status": "completed"}).status_code == 200
    assert client.get(url).json["data"]["status"] == "completed"


def test_progress_is_read_only(client):
    url = upload(client)
    with client.application.app_context():
        row = MedicalReport.query.one()
        row.status, row.progress = "recognizing", 10
        db.session.commit()
    for _ in range(4):
        data = client.get(url + "/progress").json["data"]
        assert (data["status"], data["progress"]) == ("recognizing", 10)
    assert client.post(url + "/recognize").status_code == 409
    assert client.put(url + "/indicators", json=ITEMS).status_code == 409
    assert client.get(url + "/indicators").json["data"] == []
