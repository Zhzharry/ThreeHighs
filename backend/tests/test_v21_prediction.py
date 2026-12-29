from datetime import datetime, timedelta

import pytest
from app.api.daily.advanced import features, glucose_errors, today
from app.extensions import db
from app.models import DailyRecord, VitalRecord
from test_reports import auth
from test_reports import client as client  # noqa: PLC0414 - local pytest fixture


def test_comparison(client, monkeypatch):
    path = "/api/v1/predictions/compare"
    assert client.get(path + "?field=secret").status_code == 400
    assert client.get(path).json["data"]["status"] == "insufficient"
    with client.application.app_context():
        for i in range(55):
            d = today() - timedelta(days=i)
            at = datetime.combine(d, datetime.min.time())
            day = DailyRecord(user_id=1, record_date=d, created_at=at, updated_at=at)
            db.session.add(day)
            db.session.flush()
            db.session.add(
                VitalRecord(
                    user_id=1,
                    daily_record_id=day.id,
                    measured_at=at,
                    created_at=at,
                    fasting_glucose=5 + (i % 7) * 0.2,
                    systolic_pressure=110 + i % 9,
                    diastolic_pressure=75 + i % 5,
                    postprandial_glucose=7 + (i % 10) * 0.2,
                )
            )
        db.session.commit()
    for key in (
        "fasting_glucose",
        "systolic_pressure",
        "diastolic_pressure",
        "postprandial_glucose",
    ):
        res = client.get(path + "?field=" + key)
        assert res.status_code == 200, res.json
        data = res.json["data"]
        assert data["pairs"] == 48 and data["effects"]
        assert data["base"] + sum(x["delta"] for x in data["effects"]) == pytest.approx(
            data["tree"], abs=0.01
        )
        assert bool(data["glucose"]) == key.endswith("glucose")
    assert (
        client.get(path, headers={"Authorization": auth(2)}).json["data"]["pairs"] == 0
    )

    from app.api.daily import advanced

    with advanced._busy:
        assert client.get(path).json["code"] == 50301

    def broken(*_):
        raise RuntimeError("sensitive failure")

    with monkeypatch.context() as patch:
        patch.setattr(advanced, "compare", broken)
        res = client.get(path)
        assert res.status_code == 503 and res.json["code"] == 50302
        assert b"sensitive" not in res.data
    assert client.get(path).json["data"]["status"] == "ok"


def test_lags_and_units():
    assert glucose_errors([6, 7], [5, 8]) == {"mae": 1, "rmse": 1}
    assert features(
        [(10, 6)], 11, {10: {"carbs_g": 32}, 11: {"carbs_g": 99}}, {10: 15, 11: 30}
    )[-3:] == [32, 15, None]
