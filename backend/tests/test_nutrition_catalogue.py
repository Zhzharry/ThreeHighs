"""Pinned public reference records, conflicting fields, user overrides and custom food changes."""

import json
from datetime import datetime
from types import SimpleNamespace

import pytest
import test_nutrition_review as review
from app.extensions import db
from app.models import FoodItem
from app.repositories.daily_repository import DailyRepository
from app.services.nutrition import FIELDS, catalogue, resolve
from test_nutrition_review import lunch, ok, overview, read, save, saved

app = review.app
meals = review.meals
user = review.user


def item(name, amount="100g", **kw):
    return resolve(dict(name=name, amount=amount, **kw), [])["food"]


def test_catalogue_has_sources_and_valid_measures():
    rows = catalogue().items
    assert len(rows) == 15409
    for row in rows.values():
        assert row["source"] and row["name"]
        assert set(row["per100"]) == set(FIELDS)
        assert all(v is None or 0 <= v <= 1000 for v in row["per100"].values())
        assert all(0 < weight <= 10000 for weight in row["portions"].values())


def test_sodium_precision_and_unknowns(user, meals):
    save(user, meals, {"name": "米饭", "amount": "一碗"})
    summary = read(user, meals)["summary"]
    assert summary["salt"] == overview(user)["energy"]["salt"] == 0.0038
    assert summary["missing"] == [] and set(summary["estimated"]) == set(FIELDS)
    save(
        user,
        meals,
        {"name": "手填食品", "manual_only": True, "flavor": "sweet", "fat": 0},
    )
    summary = read(user, meals)["summary"]
    assert summary["calories"] == 195 and "calories" in summary["missing"]
    assert "fat" not in summary["missing"] and summary["food_count"] == 2
    assert overview(user)["energy"]["intake_kcal"] is None


@pytest.mark.parametrize(
    "name", ["鸡蛋面", "无花果", "米粉", "豆浆", "意面", "荞麦面", "面条", "黄豆"]
)
def test_conflicting_food_states_require_confirmation(name):
    result = resolve({"name": name, "amount": "100克"}, [])
    assert len(result["candidates"]) >= 2
    assert "calories" not in result["food"]
    for c in result["candidates"]:
        assert item(name, food_id=c["food_id"])["calories"] == c["per100"]["calories"]


@pytest.mark.parametrize(
    "name,fid",
    [
        ("平果", "171688"),
        ("米饭饭", "169757"),
        ("西蓝华", "170379"),
        ("雞蛋", "173424"),
    ],
)
def test_hints_and_traditional_names(name, fid):
    result = resolve({"name": name, "amount": "100g"}, [])
    assert result["candidates"][0]["food_id"] == fid
    assert (result["food"]["estimate"]["status"] == "matched") == (name == "雞蛋")


@pytest.mark.parametrize("fid", ["169757", [], False, 0, {}, "bogus"])
def test_wrong_reference_rejected(fid):
    with pytest.raises(ValueError):
        item("苹果", food_id=fid)


def test_reference_checks():
    assert item("米饭")["calories"] == 130
    assert item("生大米")["calories"] != 130
    assert item("白馒头")["calories"] == 248
    assert item("白馒头")["salt"] == 0.455
    assert item("小米粥", "一碗")["calories"] == 94.5
    assert "sugar" not in item("小米粥", "一碗")
    assert item("黑咖啡", "250ml")["estimate"]["grams"] == pytest.approx(250.25)
    assert item("苹果", "1毫升")["estimate"]["status"] == "need_amount"
    assert "sugar" not in item("鱼肉脯")
    assert item("西红柿炒鸡蛋", "1份")["salt"] > 1
    assert "示例配方" in item("西红柿炒鸡蛋", "1份")["estimate"]["message"]


def test_invalid_legacy_auto_values_do_not_enter_summary():
    rows = [
        SimpleNamespace(
            food_text=json.dumps(
                [
                    dict(
                        name="旧食物",
                        amount="1碗",
                        calories=180,
                        salt=0,
                        estimate=dict(
                            status="ambiguous", method="fuzzy", filled=["calories"]
                        ),
                    )
                ]
            )
        )
    ]
    summary = DailyRepository._summary(rows)
    assert summary["calories"] is None and summary["salt"] == 0


def test_local_values_preserved_on_sibling_edit(app, user, meals):
    with app.app_context():
        food = FoodItem(
            name="回归测试苏打饼",
            unit="100克",
            calories_per_100g=333,
            created_at=datetime.now(),
            updated_at=datetime.now(),
        )
        db.session.add(food)
        db.session.commit()
        fid = food.id
    raw = {"name": "回归测试苏打饼", "amount": "50克", "sugar": 0}
    path = save(user, meals, raw, {"name": "米饭", "amount": "100g"})
    first = saved(user, meals)[0]
    assert first["calories"] == 166.5 and first["sugar"] == 0
    with app.app_context():
        db.session.get(FoodItem, fid).calories_per_100g = 400
        db.session.commit()
    raw["food_id"] = first["food_id"]
    ok(user.put(path, json=lunch(raw, {"name": "米饭", "amount": "1碗"})))
    assert saved(user, meals)[0] == first
    ok(user.put(path, json=lunch(raw | {"amount": "60g"})))
    assert saved(user, meals)[0]["calories"] == 240


@pytest.mark.parametrize("raw", [["meal_type"], 1, True, "meal_type"])
def test_meal_body_shape(user, meals, raw):
    assert user.post(meals, json=raw).status_code == 400


@pytest.mark.parametrize("name", ["无糖可乐", "零糖可乐", "零度可乐", "0糖可乐"])
def test_diet_drink_never_suggests_regular_cola(name):
    result = resolve({"name": name, "amount": "330ml"}, [])
    assert "calories" not in result["food"]
    assert all(c["food_id"] not in {"174852", "O0600101"} for c in result["candidates"])
    assert result["candidates"][0]["food_id"] == "2710542"


def test_powder_and_servings():
    assert item("蛋白粉")["estimate"]["status"] == "ambiguous"
    assert item("分离乳清蛋白粉", "1勺")["estimate"]["grams"] == 28.67
    assert item("大豆蛋白粉", "1勺")["estimate"]["grams"] == 45
    assert item("汉堡", "1个")["estimate"]["grams"] == 145
    assert item("紫薯")["food_id"] == "B0400301"
