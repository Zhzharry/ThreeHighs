from datetime import date

import pytest
from app.extensions import db
from app.models import BodyMeasurement
from app.services import semantic
from app.services.retrieval import ranked_answer
from test_reports import client as client  # noqa: PLC0414 - local pytest fixture


def test_no_models(client, monkeypatch, tmp_path):
    from app.services import table_layout

    monkeypatch.setattr(semantic, "ROOT", tmp_path)
    monkeypatch.setattr(table_layout, "ROOT", tmp_path)
    assert semantic.intent("体重") is None
    assert table_layout.layout(None, [None] * 6) == []
    with client.application.app_context():
        assert "195" in ranked_answer(1, "150克米饭热量")["content"]


def test_semantic(client, monkeypatch):
    if not (semantic.ROOT / "encoder.onnx").exists():
        pytest.skip("run tools/prepare_models.py first")
    with client.application.app_context():
        for uid, kg in [(1, 73), (2, 89)]:
            db.session.add(
                BodyMeasurement(user_id=uid, record_date=date(2025, 1, 1), weight_kg=kg)
            )
        db.session.commit()
        q = "上秤称出来多少公斤"
        a = ranked_answer(1, q)
        assert a["semantic"] and "73" in a["content"] and "89" not in a["content"]
        for paraphrase in ("那天秤上显示几公斤", "我现在是多少公斤"):
            found = ranked_answer(1, paraphrase)
            assert found.get("semantic") and "73" in found["content"]
        assert not ranked_answer(1, q, False)["items"]
        assert not ranked_answer(1, q, True, "2025-01-02")["items"]
        assert not ranked_answer(1, "天气怎么样")["items"]
        assert semantic.encoder().collection.count() == sum(
            map(len, semantic.INTENTS.values())
        )
        monkeypatch.setenv("ENABLE_SEMANTIC", "0")
        assert not ranked_answer(1, q)["items"]
        assert "73" in ranked_answer(1, "体重")["content"]
