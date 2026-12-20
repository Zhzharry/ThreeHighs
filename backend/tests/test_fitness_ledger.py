"""Cross-page invariants for the V1.1 daily journal."""

import pytest
import test_v11_review as suite
from test_v11_review import (
    API,
    BODY,
    ENERGY,
    MON,
    WORK,
    day,
    login,
    ok,
    overview,
    read,
    reading,
    workout,
)

app = suite.app
user = suite.user
DAILY = API + "/daily-records"


def test_meal_confirmation_is_bound_to_foods(user):
    record = read(user, DAILY + "/today")["record"]["id"]
    meals = f"{DAILY}/{record}/meals"

    def food(name):
        return {
            "meal_type": "extra",
            "foods": [
                {
                    "name": name,
                    "amount": "一份",
                    "calories": 300,
                    "sugar": 0,
                    "protein_g": 8,
                }
            ],
        }

    def energy():
        return overview(user)["energy"]

    def confirm():
        data = {
            "date": day(),
            "baseline_kcal": 2000,
            "complete": True,
            "meal_revision": energy()["meal_revision"],
        }
        ok(user.put(ENERGY, json=data))
        assert energy()["complete"]
        return data

    def invalidated(old):
        assert energy()["deficit_kcal"] is None
        assert user.put(ENERGY, json=old).status_code == 409
        assert not energy()["complete"]

    ok(user.post(meals, json=food("甲")))
    assert energy()["sugar"] == 0 and energy()["fiber_g"] is None
    data = confirm()
    other = ok(user.post(meals, json=food("乙")))
    invalidated(data)
    data = confirm()
    path = API + "/meals/" + str(other["id"])
    ok(user.put(path, json=food("丙")))
    invalidated(data)
    assert energy()["protein_g"] == 16
    data = confirm()
    ok(user.delete(path))
    invalidated(data)
    confirm()
    assert energy()["deficit_kcal"] == 1700


def test_pressure_partial_edit_atomic(user):
    record = read(user, DAILY + "/today")["record"]["id"]
    path = f"{DAILY}/{record}/vitals"
    ok(user.patch(path, json={"systolic_pressure": 120, "diastolic_pressure": 80}))
    assert user.patch(path, json={"diastolic_pressure": 130}).status_code == 400
    assert read(user, DAILY + "/today")["vitals"]["diastolic_pressure"] == 80


@pytest.mark.parametrize("source", ["body", "training", "manual"])
def test_calendar_marks_without_creating_diaries(app, user, source):
    d = day(2)
    if source == "body":
        ok(user.put(BODY, json={"date": d, "weight_kg": 79}))
    elif source == "training":
        ok(user.post(WORK, json=workout(2)))
    else:
        ok(user.post(MON, json=reading(2, glucose=5.3)))

    def dates(client):
        return {
            x["date"] for x in read(client, DAILY + "/calendar", month=d[:7])["days"]
        }

    assert d in dates(user)
    assert d not in dates(login(app, "second"))
    assert user.get(DAILY + "?date=" + d).status_code == 404


def test_rolling_window_counts_only_real_days(user):
    for offset, weight in ((7, 90), (6, 82), (0, 78)):
        ok(user.put(BODY, json={"date": day(offset), "weight_kg": weight}))
    (row,) = overview(user, days=1)["measurements"]
    assert (row["avg7_days"], row["avg7_kg"]) == (2, 80)
