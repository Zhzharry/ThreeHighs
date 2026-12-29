import pytest
from test_reports import client as client  # noqa: PLC0414 - local pytest fixture

URL = "/api/v1/nutrition/optimize"
BASE = {
    "foods": ["169757", "171077", "170379"],
    "calories": 520,
    "protein_g": 30,
    "salt": 1,
}


def test_consent_required(client):
    client.application.config["HEALTH_CONSENT_REQUIRED"] = True
    for url in (URL, "/api/v1/predictions/compare", "/api/v1/fitness/progress"):
        assert client.get(url).json["code"] == 40303
    assert client.post(URL, json=BASE).json["code"] == 40303


def test_solve_and_readback(client):
    assert len(client.get(URL).json["data"]) == 8
    r = client.post(URL, json=BASE)
    assert r.status_code == 200, r.json
    data = r.json["data"]
    assert abs(data["summary"]["calories"] - 520) <= 26
    assert data["summary"]["protein_g"] >= 30
    assert data["summary"]["salt"] <= 1
    for f in data["foods"]:
        assert (
            f["estimate"]["status"] == "matched" and 20 <= f["estimate"]["grams"] <= 300
        )
    assert client.post(URL, json={**BASE, "salt": 0}).status_code == 422
    assert client.post(URL, json=BASE, headers={"Authorization": ""}).status_code == 401


@pytest.mark.parametrize(
    "patch",
    [
        {"calories": True},
        {"calories": -1},
        {"protein_g": "xx"},
        {"foods": ["169757"] * 2},
        {"foods": [{}, "169757"]},
        {"meal_type": "xx"},
    ],
)
def test_bounds(client, patch):
    assert client.post(URL, json={**BASE, **patch}).status_code == 400
