from test_reports import client, auth
from app.api.nutrition.smart import parse_label
import pytest


def test_draft(client):
    path = "/api/v1/nutrition/"
    draft = client.post(
        path + "parse", json={"text": "今天早上吃了两个鸡蛋、一杯250ml牛奶、100克燕麦"}
    ).json["data"]
    assert draft["meal_type"] == "breakfast"
    assert [r["amount"] for r in draft["foods"]] == ["两个", "250ml", "100克"]
    key = client.post(
        path + "templates",
        json={"name": "常用", "foods": [{"name": "米饭", "amount": "150克"}]},
    ).json["data"]["id"]
    assert (
        client.delete(
            path + "templates?id=" + str(key), headers={"Authorization": auth(2)}
        ).status_code
        == 404
    )
    assert client.get(path + "templates").json["data"]["recent"] == []


def test_label():
    f = parse_label("每100克\n能量 418.4 kJ\n钠 400mg 20%\n脂肪 2.3g\n饱和脂肪 1g")
    assert (
        f["calories"] == 100 and f["fat"] == 2.3 and f["salt"] == 1 and "sugar" not in f
    )
    with pytest.raises(ValueError):
        parse_label("每份\n能量 18kcal")


def test_label_serving(client, monkeypatch):
    from test_reports import png
    from io import BytesIO
    from app.api.nutrition import smart

    monkeypatch.setattr(
        smart, "_recognize", lambda image: ("每100ml\n能量418.4kJ\n钠400mg\n脂肪0g", 98)
    )

    def scan(size):
        return client.post(
            "/api/v1/nutrition/label",
            data=dict(file=(BytesIO(png()), "label.png"), serving=size),
        )

    r = scan("250").json["data"]
    assert r["per_100"]["salt"] == 1
    assert r["food"] == dict(
        name="包装食品", manual_only=True, amount="250ml", calories=250, fat=0, salt=2.5
    )
    for invalid in ("0", "5001", "NaN", "-100", "1g"):
        assert scan(invalid).status_code == 400


def test_label_ocr_real(client):
    from PIL import Image, ImageDraw, ImageFont
    from io import BytesIO

    page = Image.new("RGB", (1100, 480), "white")
    try:
        font = ImageFont.truetype("arial.ttf", 62)
    except OSError:
        font = ImageFont.load_default(size=62)
    draw = ImageDraw.Draw(page)
    for i, line in enumerate(
        ("Per 100 g", "Energy 100 kcal", "Protein 10 g", "Sodium 400 mg")
    ):
        draw.text((60, 30 + i * 105), line, font=font, fill="black")
    buf = BytesIO()
    page.save(buf, format="PNG")
    buf.seek(0)
    result = client.post(
        "/api/v1/nutrition/label", data=dict(file=(buf, "table.png"), serving="150")
    )
    assert result.status_code == 200, result.json
    food = result.json["data"]["food"]
    assert (
        food["calories"] == 150 and food["protein_g"] == 15 and food["salt"] == 1.5
    ), food
