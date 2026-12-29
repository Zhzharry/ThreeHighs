from app.services.strength import strength
from test_reports import client as client  # noqa: PLC0414 - local pytest fixture


def test_progression(client):
    data = {
        "date": "2025-03-01",
        "name": "背",
        "intensity": "general",
        "weight_kg": 70,
        "duration_min": 30,
        "exercises": [
            {
                "name": "高位下拉",
                "mode": "per_side",
                "sets": [{"weight_kg": 40, "reps": 8, "rpe": 8}] * 4
                + [{"weight_kg": 20, "reps": 3}],
            }
        ],
    }
    assert client.post("/api/v1/fitness/workouts", json=data).status_code == 201
    url = "/api/v1/fitness/progress?date=2025-03-01&target_reps="
    a = client.get(url + "8").json["data"]["training"]["records"][0]["strength"]
    assert (
        a["epley"] == 50.7
        and a["min_rir"] == 2
        and a["reached"] == a["working_sets"] == 4
    )
    assert "教练" in a["hint"] and a["unit"] == "kg/侧"
    assert (
        client.get(url + "10").json["data"]["training"]["records"][0]["strength"][
            "reached"
        ]
        == 0
    )
    assert client.get(url + "0").status_code == 400


def test_strength_boundaries():
    def compute(mode="total", reps=1, **kwargs):
        return strength(
            [{"mode": mode, "sets": [dict(weight_kg=20, reps=reps, **kwargs)]}], 1
        )

    assert compute()["epley"] == 20 and compute()["min_rir"] is None
    assert compute(reps=11)["epley"] is None
    assert "保持" in compute(rpe=10)["hint"]
    assert all(compute(m) is None for m in ("assisted", "timed", "bodyweight"))
