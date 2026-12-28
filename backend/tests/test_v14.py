from test_reports import client, auth, upload, pdf, BASE
from app.services.retrieval import ranked_answer
import pytest


def test_correction(client):
    url = upload(client, pdf("GLU 5.32 mmol/L 3.9-6.1"), "test.pdf")
    assert (
        client.get(url + "/original", headers={"Authorization": auth(2)}).status_code
        == 404
    )
    assert client.get(url + "/original").data.startswith(b"%PDF")
    client.post(url + "/recognize")
    item = client.get(url + "/indicators").json["data"][0]
    assert item["status"] == "normal"
    item["value"] = "7.32"
    fixed = client.put(url + "/indicators", json={"items": [item]}).json["data"][0]
    assert (fixed["status"], fixed["risk_level"]) == ("high", "medium")
    assert client.patch(url, json={"action": "confirm"}).status_code == 200
    assert client.get(
        "/api/v1/daily-records/summary?date="
        + client.get(url).json["data"]["report_date"]
    ).json["data"]["alerts"]
    assert client.get(BASE + "/history?q=missing").json["data"]["total"] == 0


@pytest.mark.parametrize(
    "question", ["我想知道150克米饭的热量", "今天吃150克米饭有多少热量", "一碗米饭热量"]
)
def test_food(client, question):
    with client.application.app_context():
        r = ranked_answer(1, question)
        assert r["items"][0]["source"] == "nutrition_catalogue"
        if "150" in question:
            assert "195" in r["content"]


@pytest.mark.parametrize("question, expected", [
    ("米饭的热量是多少呢", "130"),
    ("米饭的热量是多杀呢", "130"),
    ("请问，我想知道米饭的热量大概是多少呢？", "130"),
    ("150克米饭的热量是多少呢？", "195"),
    ("一碗米饭有多少大卡呀", None),
])
@pytest.mark.parametrize("personal", [True, False])
def test_conversational_food_lookup(client, question, expected, personal):
    with client.application.app_context():
        result = ranked_answer(1, question, personal)
        assert [r["source"] for r in result["items"]] == ["nutrition_catalogue"]
        if expected:
            assert expected in result["content"]
        if expected == "130":
            assert "每100 g" in result["content"]


def test_diary_not_replaced_with_catalogue(client):
    with client.application.app_context():
        for q in ("我想知道我今天吃了米饭的热量是多少呢", "我今天摄入了多少热量"):
            assert not ranked_answer(1, q, True)["items"]
