from pathlib import Path

import pytest
from app import create_app
from app.config import Config
from app.extensions import db
from app.models import FoodItem
from app.services.nutrition import custom_entries
from flask_migrate import downgrade, upgrade
from sqlalchemy import inspect

FOODS = "/api/v1/admin/foods"
VALUES = {
    "calories": 125,
    "carbs_g": 21.5,
    "protein_g": 4.25,
    "fiber_g": 1.12,
    "fat": 2,
    "sugar": 0,
    "salt": 0.03,
}


class FoodConfig(Config):
    APP_ENV = "testing"
    TESTING = AUTO_CREATE_TABLES = AUTH_REQUIRED = True
    SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
    SEED_DEMO = PERSIST_DEMO_STATE = RATELIMIT_ENABLED = False
    RATELIMIT_STORAGE_URI = "memory://"
    UPLOAD_FOLDER = "unused-test-uploads"
    ADMIN_USERNAME = ADMIN_PASSWORD = "food-test"
    ADMIN_PASSWORD_HASH = ""


def data(response):
    assert response.status_code == 200, response.json
    assert response.json["code"] == 0
    return response.json["data"]


@pytest.fixture
def admin():
    app = create_app(FoodConfig)
    client = app.test_client()
    login = client.post(
        "/api/v1/auth/admin-login",
        json={"username": "food-test", "password": "food-test"},
    )
    client.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + data(login)["token"]
    return client


def test_seven_values_round_trip(admin):
    food = data(admin.post(FOODS, json={"name": "测试谷物", **VALUES}))
    assert food["unit"] == "100g"
    assert {key: food[key] for key in VALUES} == VALUES
    with admin.application.app_context():
        row = db.session.get(FoodItem, food["id"])
        assert float(row.carbs_per_100g) == VALUES["carbs_g"]
        assert float(row.protein_per_100g) == VALUES["protein_g"]
        assert float(row.fiber_per_100g) == VALUES["fiber_g"]
    items = data(admin.get(FOODS, query_string={"keyword": "谷物"}))["items"]
    assert items == [food]


def test_missing_zero_and_explicit_clear(admin):
    food = data(
        admin.post(FOODS, json={"name": "测试茶", "fiber_g": " ", "salt": None})
    )
    assert all(food[key] is None for key in VALUES)
    path = f"{FOODS}/{food['id']}"
    updated = data(admin.put(path, json={"name": food["name"], **VALUES, "fiber_g": 0}))
    assert updated["fiber_g"] == 0
    assert updated["sugar"] == 0
    data(
        admin.put(
            path, json={"name": food["name"], "carbs_g": None, "fat": "", "calories": 0}
        )
    )
    saved = data(admin.get(FOODS))["items"][0]
    assert {key: saved[key] for key in VALUES} == {
        **VALUES,
        "carbs_g": None,
        "fat": None,
        "calories": 0,
        "fiber_g": 0,
    }


def test_partial_edit_preserves_nonstandard_unit(admin):
    old = {"name": "旧食物", "category": "主食", "unit": "50g", "calories": 88}
    food = data(admin.post(FOODS, json=old))
    edited = data(
        admin.put(f"{FOODS}/{food['id']}", json={"name": old["name"], "protein_g": 3})
    )
    assert {key: edited[key] for key in old} == old
    assert edited["protein_g"] == 3
    assert edited["carbs_g"] is None
    assert edited["can_estimate"] is False
    assert "单位" in edited["estimate_reason"]


@pytest.mark.parametrize(
    "unit,eligible",
    [
        ("100g", True),
        ("100克", True),
        ("100 G", True),
        ("１００　Ｇ", True),
        ("100ml", False),
        ("50g", False),
        ("一碗", False),
    ],
)
def test_estimate_units_match_catalogue(admin, unit, eligible):
    food = data(admin.post(FOODS, json={"name": "合成食物", "unit": unit, "salt": 0}))
    assert food["unit"] == unit
    assert food["can_estimate"] is eligible
    assert bool(food["estimate_reason"]) is not eligible
    assert data(admin.get(FOODS))["items"] == [food]
    with admin.application.app_context():
        assert bool(custom_entries()) is eligible


def test_estimate_eligibility_changes_with_values_and_unit(admin):
    food = data(admin.post(FOODS, json={"name": "测试饮品", "can_estimate": True}))
    assert food["can_estimate"] is False
    assert "营养值" in food["estimate_reason"]
    path = f"{FOODS}/{food['id']}"

    def edit(**changes):
        return data(admin.put(path, json={"name": food["name"], **changes}))

    assert edit(fiber_g=0)["can_estimate"] is True
    assert edit(unit="一杯")["can_estimate"] is False
    enabled = edit(unit="100 克")
    assert enabled["can_estimate"] is True
    assert enabled["estimate_reason"] == ""
    cleared = edit(fiber_g=None)
    assert cleared["can_estimate"] is False
    assert data(admin.get(FOODS))["items"] == [cleared]


@pytest.mark.parametrize(
    "food_id,name,kcal", [(10001, "糙米饭", 116), (10002, "燕麦粥", 68)]
)
def test_demo_food_follows_catalogue_after_supplement(admin, food_id, name, kcal):
    food = data(admin.post(FOODS, json={"name": name, "calories": kcal}))
    with admin.application.app_context():
        row = db.session.get(FoodItem, food["id"])
        row.id = food_id
        db.session.commit()
    demo = data(admin.get(FOODS))["items"][0]
    assert demo["can_estimate"] is False
    assert "演示" in demo["estimate_reason"]
    for field in ("carbs_g", "protein_g", "fiber_g"):
        update = {"name": name, "carbs_g": None, "protein_g": None, "fiber_g": None}
        update[field] = 0
        edited = data(admin.put(f"{FOODS}/{food_id}", json=update))
        with admin.application.app_context():
            assert edited["can_estimate"] is bool(custom_entries())
        assert bool(edited["estimate_reason"]) is not edited["can_estimate"]
        assert data(admin.get(FOODS))["items"] == [edited]


@pytest.mark.parametrize(
    "key,bad",
    [
        ("calories", True),
        ("carbs_g", -1),
        ("protein_g", "NaN"),
        ("fiber_g", "inf"),
        ("fat", "abc"),
        ("sugar", 100000),
        ("salt", False),
    ],
)
def test_invalid_nutrient_rejected(admin, key, bad):
    response = admin.post(FOODS, json={"name": "测试", key: bad})
    assert response.status_code == 400
    assert key in response.json["message"]
    assert data(admin.get(FOODS))["total"] == 0


def test_food_migration_preserves_legacy_values(monkeypatch):
    class MigrationConfig(FoodConfig):
        AUTO_CREATE_TABLES = False

    monkeypatch.setattr("logging.config.fileConfig", lambda *args, **kwargs: None)
    directory = str(Path(__file__).resolve().parents[1] / "migrations")
    with create_app(MigrationConfig).app_context():
        upgrade(directory, revision="f10000000003")
        with db.engine.begin() as conn:
            conn.execute(
                db.text(
                    "INSERT INTO food_items (name, unit, sugar_per_100g, created_at, updated_at) "
                    "VALUES ('旧食物', '50g', 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
                )
            )
        upgrade(directory, revision="f20000000001")
        row = FoodItem.query.one()
        assert row.carbs_per_100g is row.protein_per_100g is row.fiber_per_100g is None
        assert row.sugar_per_100g == 0 and row.salt_per_100g is None
        db.session.remove()
        downgrade(directory, revision="f10000000003")
        columns = {col["name"] for col in inspect(db.engine).get_columns("food_items")}
        assert not columns.intersection(
            {"carbs_per_100g", "protein_per_100g", "fiber_per_100g"}
        )
        assert db.session.execute(
            db.text("SELECT unit, sugar_per_100g FROM food_items")
        ).one() == ("50g", 0)
