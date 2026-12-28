from test_reports import client, auth, upload
from app.models import User, MedicalReport
from app.extensions import db


def test_close(client):
    url = upload(client)
    assert client.delete("/api/v1/me/account", json={}).status_code == 400
    assert client.get(url).status_code == 200
    assert client.delete("/api/v1/me/account", json={"confirmation": "永久注销"}).json[
        "data"
    ]["closed"]
    assert client.get(url).status_code in (401, 403)
    with client.application.app_context():
        assert db.session.get(User, 2).status == 1
        assert not MedicalReport.query.count()
