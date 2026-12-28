from test_reports import client, auth, png
from io import BytesIO


def test_progress(client):
    base = "/api/v1/fitness/"
    for reps in (8, 9):
        r = client.post(
            base + "workouts",
            json=dict(
                date="2025-03-01",
                name="背",
                intensity="general",
                weight_kg=70,
                duration_min=30,
                exercises=[
                    dict(
                        name="高位下拉",
                        mode="per_side",
                        sets=[dict(weight_kg=40, reps=reps)] * 4,
                    )
                ],
            ),
        )
        assert r.status_code == 201, r.json
    t = client.get(base + "progress?date=2025-03-01").json["data"]["training"]
    assert t["records"][0]["change"] == 12.5 and t["groups"][0]["sets"] == 8
    assert client.put(base + "progress", json={"weekly": 1.5}).status_code == 400
    assert (
        client.post(
            base + "photo", data={"file": (BytesIO(png()), "a.png")}
        ).status_code
        == 200
    )
    assert (
        client.get(base + "photo", headers={"Authorization": auth(2)}).status_code
        == 404
    )
    assert client.delete(base + "photo").status_code == 200
