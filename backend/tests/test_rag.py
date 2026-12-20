"""Run from backend with python -m pytest tests/test_rag.py or python -m tests.test_rag."""

import gc
import statistics
import time
import tracemalloc
from datetime import datetime

import pytest
from flask import Flask, g
from sqlalchemy import event
from sqlalchemy.orm import Session

from app.api import api_bp
from app.extensions import db
from app.models import (
    AiConversation, AiMessage, Announcement, DailyRecord, FoodItem, HealthAlert,
    HealthProfile, ReportIndicator, VitalRecord,
)
from app.repositories import AiRepository
from app.services.rag_demo import RagDemoService


NOW = datetime(2026, 8, 18, 10)
TIMES = dict(created_at=NOW, updated_at=NOW)
URL = "/api/v1/ai/conversations"


def memory_app():
    app = Flask(__name__)
    app.config.update(TESTING=True, SQLALCHEMY_DATABASE_URI="sqlite:///:memory:")
    db.init_app(app)
    app.register_blueprint(api_bp)

    @app.before_request
    def identity():
        g.identity = {"user_id": 7}

    return app


@pytest.fixture
def client():
    app = memory_app()
    with app.app_context():
        db.create_all()
        yield app.test_client()
        db.session.remove()
        db.engine.dispose()


def notice(status, name):
    return Announcement(title=name, content=name, publish_status=status, created_by=1, **TIMES)


def food(i):
    return dict(id=i, name=f"food-{i}", calories_per_100g=100, **TIMES)


def measure(label, operation, repeats=15):
    operation()
    times = []
    for _ in range(repeats):
        start = time.perf_counter()
        operation()
        times.append((time.perf_counter() - start) * 1000)

    counts = {"sql": 0, "objects": 0}

    def query(*args):
        counts["sql"] += 1

    def loaded(*args):
        counts["objects"] += 1

    event.listen(db.engine, "before_cursor_execute", query)
    event.listen(Session, "loaded_as_persistent", loaded)
    try:
        operation()
    finally:
        event.remove(db.engine, "before_cursor_execute", query)
        event.remove(Session, "loaded_as_persistent", loaded)
    gc.collect()
    tracemalloc.start()
    operation()
    peak = tracemalloc.get_traced_memory()[1]
    tracemalloc.stop()
    print(label, f"median={statistics.median(times):.3f}ms peak={peak / 1024:.1f}KiB", counts)


def benchmark():
    with memory_app().app_context():
        db.create_all()
        for size, start in [(10, 1), (10000, 11)]:
            db.session.execute(FoodItem.__table__.insert(), [food(i) for i in range(start, size + 1)])
            db.session.commit()
            answer = lambda: RagDemoService.answer(7, "benchmark")
            hits = answer()["items"]
            assert len(hits) == 3
            print(size, [item["source_id"] for item in hits])
            measure(f"food={size}", answer)

        for i in range(20):
            db.session.add(AiConversation(id=i + 1, user_id=7, title=str(i), **TIMES))
            db.session.add(AiMessage(conversation_id=i + 1, user_id=7, role="user",
                                     content=str(i), created_at=NOW))
        db.session.commit()
        measure("conversations=20", lambda: AiRepository.list(1, 20, 7))



def messages_url(client):
    created = client.post(URL, json={"title": "问答", "related_date": "2024-02-29"}).get_json()
    return f"{URL}/{created['data']['conversation_id']}/messages"


@pytest.mark.parametrize("size", [0, 1, 2, 3, 15])
def test_real_hits_and_history(client, size):
    db.session.add_all(FoodItem(**food(i)) for i in range(1, size + 1))
    db.session.commit()
    url = messages_url(client)
    data = client.post(url, json={"content": "问题"}).get_json()["data"]
    retrieval = data["retrieval"]
    items = retrieval["items"]
    assert retrieval["collection"] == "database_demo_rag"
    assert retrieval["mode"] == "no_llm_first_last_random"
    assert retrieval["hit_count"] == len(items) == min(size, 3)
    assert [item["position"] for item in items] == ["first", "last", "random"][:size]
    assert items == RagDemoService.answer(7, "问题")["items"]
    assert len({item["source_id"] for item in items}) == len(items)
    if size:
        assert items[0]["source_id"] == "1"
        if size > 1:
            assert items[1]["source_id"] == str(size)
        assert len(data["assistant_message"]["content"].splitlines()) == len(items)
    else:
        assert "暂无" in data["assistant_message"]["content"]
    assert client.get(url).get_json()["data"] == [data["user_message"], data["assistant_message"]]
    assert client.get(URL).get_json()["data"]["items"][0]["last_message"] == data["assistant_message"]["content"]


def test_public_mode_skips_all_private_queries(client):
    db.session.add_all([
        HealthProfile(user_id=7, medication="secret", **TIMES),
        DailyRecord(user_id=7, record_date=NOW.date(), summary="secret", **TIMES),
        FoodItem(**food(1)), notice("draft", "draft-only"), notice("published", "公开"),
        notice("offline", "offline-only"),
    ])
    db.session.commit()
    url = messages_url(client)
    statements = []

    def record(conn, cursor, statement, *args):
        statements.append(statement)

    event.listen(db.engine, "before_cursor_execute", record)
    try:
        response = client.post(url, json={"content": "问题", "use_daily_context": False})
    finally:
        event.remove(db.engine, "before_cursor_execute", record)
    data = response.get_json()["data"]
    assert [x["source"] for x in data["retrieval"]["items"]] == ["food_items", "announcements"]
    for model in (HealthProfile, DailyRecord, VitalRecord, ReportIndicator, HealthAlert):
        assert model.__tablename__ not in " ".join(statements)
    for text in ("draft-only", "offline-only", "secret"):
        assert text not in str(data)
        assert text not in str(client.get(url).get_json())
    assert "公开" in data["assistant_message"]["content"]
    private = client.post(url, json={"content": "问题"}).get_json()["data"]
    assert "secret" in private["assistant_message"]["content"]
    assert "公开" in private["assistant_message"]["content"]
    assert len({(x["source"], x["source_id"]) for x in private["retrieval"]["items"]}) == 3


def test_only_unpublished_or_other_users(client):
    db.session.add_all([
        notice("draft", "hidden"), notice("offline", "hidden"),
        HealthProfile(user_id=8, medication="other", **TIMES),
        DailyRecord(user_id=8, record_date=NOW.date(), **TIMES),
        VitalRecord(user_id=8, daily_record_id=1, created_at=NOW),
        ReportIndicator(user_id=8, report_id=1, indicator_name="other", value="1",
                        result_status="normal", created_at=NOW),
        HealthAlert(user_id=8, title="other", content="other", description="other",
                    alert_type="pressure", record_date=NOW.date(), source_type="vital",
                    risk_level="low", created_at=NOW),
    ])
    db.session.commit()
    assert RagDemoService.retrieve(7) == []
    assert RagDemoService.retrieve(8, use_daily_context=False) == []
    assert len(RagDemoService.retrieve(8)) == 3
    foreign = AiRepository.create("other", user_id=8)["conversation_id"]
    url = f"{URL}/{foreign}"
    assert client.post(url + "/messages", json={"content": "test"}).status_code == 404
    assert client.get(url + "/messages").status_code == 404
    assert client.delete(url).status_code == 404
    assert client.get(URL).get_json()["data"]["total"] == 0
    assert AiMessage.query.count() == 0


@pytest.mark.parametrize("body", [
    [], [1], False, {}, {"content": 1}, {"content": "  \n"}, {"content": "a" * 2001},
    {"content": "x", "use_daily_context": "false"}, {"content": "x", "use_daily_context": 0},
    {"content": "x", "use_daily_context": None}, {"content": "x", "related_date": "2026-02-29"},
])
def test_bad_message(client, body):
    response = client.post(messages_url(client), json=body)
    assert response.status_code == 400 and response.get_json()["code"] == 40001
    assert AiMessage.query.count() == 0


def test_bad_conversation_and_query(client):
    for body in ([], {"title": " "}, {"title": "题" * 101}, {"source": 123},
                 {"source": "s" * 31}, {"related_date": "2026-8-1"}, {"related_date": []}):
        assert client.post(URL, json=body).status_code == 400
    assert client.post(URL, data="{", content_type="application/json").status_code == 400
    assert AiConversation.query.count() == 0
    assert client.get(URL + "?page_size=abc").status_code == 400
    assert client.get(URL + "?page=0").status_code == 400
    assert client.get(URL + f"/{2**63}/messages").status_code == 404
    assert client.get("/api/v1/ai/context/today?date=2026-02-29").status_code == 400


def test_context_read_only(client):
    url = "/api/v1/ai/context/today?date=2026-08-18"
    assert client.get(url).get_json()["data"]["risk_cards"] == []
    assert DailyRecord.query.count() == 0
    db.session.add(DailyRecord(id=5, user_id=7, record_date=NOW.date(), **TIMES))
    db.session.add(VitalRecord(daily_record_id=5, user_id=7, systolic_pressure=118, created_at=NOW))
    db.session.commit()
    cards = client.get(url).get_json()["data"]["risk_cards"]
    assert cards == [{"label": "收缩压", "value": "118", "unit": "mmHg", "level": "low"}]


def test_exchange_rollback(client):
    url = messages_url(client)

    def fail_assistant(mapper, connection, target):
        if target.role == "assistant":
            raise RuntimeError("insert failed")

    event.listen(AiMessage, "before_insert", fail_assistant)
    try:
        with pytest.raises(RuntimeError, match="insert failed"):
            client.post(url, json={"content": "test"})
    finally:
        event.remove(AiMessage, "before_insert", fail_assistant)
    assert AiMessage.query.count() == 0


def test_bounded_loads_and_stable_order(client):
    db.session.execute(FoodItem.__table__.insert(), [food(i) for i in range(1, 501)])
    db.session.add_all([notice("published", "a"), notice("published", "b")])
    db.session.commit()
    loaded = []

    def on_load(session, row):
        loaded.append(row)

    event.listen(Session, "loaded_as_persistent", on_load)
    try:
        hits = RagDemoService.retrieve(7, "test")
    finally:
        event.remove(Session, "loaded_as_persistent", on_load)
    assert len(loaded) <= 3
    assert hits[0].source == "food_items" and hits[0].source_id == "1"
    assert hits[1].source == "announcements" and hits[1].source_id == "2"
    assert len({(hit.source, hit.source_id) for hit in hits}) == 3
    assert hits == RagDemoService.retrieve(7, "test")


def test_conversation_page_isolation(client):
    for i in range(3):
        db.session.add(AiConversation(id=i + 1, user_id=7, title=str(i), **TIMES))
    for i, owner in enumerate([7, 7, 8]):
        db.session.add(AiMessage(id=i + 1, conversation_id=3, user_id=owner,
                                 role="user", content=str(i), created_at=NOW))
    db.session.commit()
    data = client.get(URL + "?page_size=2").get_json()["data"]
    assert data["total"] == 3
    assert [(item["id"], item["last_message"]) for item in data["items"]] == [(3, "1"), (2, "")]
    assert client.get(URL + "?page_size=2&page=2").get_json()["data"]["items"][0]["id"] == 1


if __name__ == "__main__":
    benchmark()
