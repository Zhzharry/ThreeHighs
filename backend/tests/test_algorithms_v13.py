"""Isolated, reproducible checks for the V1.3 calculation and retrieval paths."""

from datetime import date, timedelta

import pytest
from app.extensions import db
from app.models import HealthReading
from app.services.forecast import forecast, vital_trends
from app.services.health_rules import deviations, risk
from app.services.insights import meal_insights
from app.services.nutrition import summarize
from app.services.report_files import ReportError
from app.services.report_indicators import extract_indicators
from app.services.retrieval import ranked_answer
from test_reports import client  # noqa: F401

DAY = date(2026, 5, 30)


@pytest.mark.parametrize(
    "name,value,unit,reference,status",
    [
        ("总胆固醇", "4.20", "mmol/L", "3.0-5.2", "normal"),
        ("TG", "2.20", "mmol/L", "<2.20", "high"),
        ("HDL-C", "1.0", "mmol/L", "≥1.0", "normal"),
        ("LDL-C", "2.3", "mmol/L", "<2.9", "normal"),
        ("HbA1c", "5.7", "%", "4.0-6.0", "normal"),
        ("尿酸", "260", "μmol/L", "200-440", "normal"),
        ("空腹血糖", "5.2", "mmol/L", "3.9-6.1", "normal"),
        ("葡萄糖", "3.3", "mmol/L", "3.9-6.1", "low"),
        ("谷丙转氨酶", "25", "U/L", "10-40", "normal"),
        ("肌酐", "88", "μmol/L", "65-104", "normal"),
        ("白细胞", "6.2", "10^9/L", "4-10", "normal"),
        ("血红蛋白", "135", "g/L", "130-175", "normal"),
    ],
)
def test_lab_table(name, value, unit, reference, status):
    [row] = extract_indicators(f"{name}\n{value}\n{unit}\n{reference}")
    assert (row["value"], row["status"]) == (value, status)


@pytest.mark.parametrize(
    "text",
    [
        "GLU 3.9-6.1",
        "TC 参考值 5.2",
        "报告编号 12345",
        "参考范围 GLU 7.2 mmol/L",
        "TG 2 3 mmol/L",
    ],
)
def test_no_false_positive(text):
    with pytest.raises(ReportError):
        extract_indicators(text)


def test_mixed_flags_and_alias():
    first, second = extract_indicators(
        "空腹血糖 (FBG) 5.2 ↑ mmol/L 3.9-6.1  TC 4.3 mmol/L"
    )
    assert first["status"] == second["status"] == "unknown"
    assert extract_indicators("GLU 5.2 mmol/L")[0]["indicator_name"] == "葡萄糖"


def test_forecast_slopes_and_future_exclusion():
    points = [
        {"date": (DAY - timedelta(days=i)).isoformat(), "systolic_pressure": 145 - i}
        for i in range(24)
    ]
    expected = forecast(points, DAY, 3)
    assert expected["metrics"]["systolic_pressure"]["method"] == "damped_trend"
    assert expected["metrics"]["systolic_pressure"]["validation_mae"] >= 0
    a, b, c = [p["systolic_pressure"] for p in expected["predictions"]]
    assert a < b < c
    assert (
        forecast(
            points + points + [{"date": "2026-05-31", "systolic_pressure": 60}], DAY, 3
        )
        == expected
    )
    assert forecast(points[:6], DAY, 3)["predictions"] == []


def test_measurements_and_private_search(client):  # noqa: F811
    with client.application.app_context():
        for owner, clock, pressure in [
            (1, "07:00", 125),
            (1, "07:00", 125),
            (1, "10:00", 135),
            (2, "11:00", 159),
        ]:
            db.session.add(
                HealthReading(
                    user_id=owner,
                    reading_date=DAY,
                    context="morning",
                    reading_time=clock,
                    systolic_pressure=pressure,
                )
            )
        db.session.commit()
        trends = vital_trends(1, DAY, "7d", None, None, {})
        assert trends["points"][-1]["systolic_pressure"] == 130
        answer = ranked_answer(1, "2026-05-30我的高压")
        assert "135" in answer["content"] and "159" not in answer["content"]
        assert not ranked_answer(1, "血压", False)["items"]
        assert not ranked_answer(1, "血压", True, "2026-05-29")["items"]
        assert not ranked_answer(1, "血压需要停药吗")["items"]
        assert "195" in ranked_answer(1, "150克米饭热量", False)["content"]


def test_personal_deviation_not_same_day():
    rows = [
        {
            "date": str(i),
            "context": "lab",
            "source": "manual",
            "flags": [],
            "tc": 5 if i < 7 else 7,
            "systolic_pressure": None,
            "diastolic_pressure": None,
            "glucose": None,
            "tg": None,
            "ldl": None,
            "hdl": None,
        }
        for i in range(8)
    ]
    rows.append(dict(rows[-1], context="other", flags=[]))
    deviations(rows)
    assert not any(r["flags"] for r in rows[:-2])
    assert "40%" in rows[-2]["flags"][0] and not rows[-1]["flags"]
    assert risk({"fasting_glucose": 9, "demo_fields": ["fasting_glucose"]}) == "low"


def test_insights_completeness_and_aggregation():
    foods = [
        {"name": "A", "salt": 1},
        {"name": "B", "salt": 1},
        {"name": "B", "salt": 2},
    ]
    text = "".join(meal_insights(foods, summarize(foods)))
    assert "75%" in text and "贡献最多的食物为B" in text and "3 g" in text and "未填" in text
    foods.append({"name": "未知"})
    assert "贡献最多" not in "".join(meal_insights(foods, summarize(foods)))
