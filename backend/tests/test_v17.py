from test_reports import client, pdf, BASE
from io import BytesIO


def test_pair_and_report(client):
    for ctx in ["premeal", "post1h", "post2h", "bedtime", "random"]:
        assert (
            client.post(
                "/api/v1/monitoring",
                json=dict(date="2025-06-07", glucose=5, context=ctx),
            ).json["code"]
            == 0
        )
    for i in (1, 2):
        data = pdf(f"GLU {i}.32 mmol/L 1.0-6.1")

        def send():
            return client.post(
                BASE + "/upload",
                data=dict(
                    report_date=f"2025-06-0{i}",
                    file=(BytesIO(data), "sample.pdf"),
                    duplicate="reject",
                ),
            )

        url = BASE + "/" + str(send().json["data"]["report_id"])
        assert send().status_code == 409
        assert (
            client.post(url + "/recognize").json["data"]["status"] == "review_pending"
        )
        assert client.patch(url, json={"action": "confirm"}).status_code == 200
    review = client.get("/api/v1/monitoring/review?date=2025-06-07").json["data"]
    assert len(review["stats"]) == 5
    assert review["reports"]["items"][0]["delta"] == 1
