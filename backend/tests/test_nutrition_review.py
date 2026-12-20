"""营养预览、餐食快照和体测能量的黑盒回归。只通过公开 HTTP 接口读写。"""

import math

import pytest
import test_v11_review as suite
from test_v11_review import API, CONSENT, ENERGY, day, denied, login, ok, overview, read

app = suite.app
user = suite.user
RESOLVE = API + "/nutrition/resolve"
DAILY = API + "/daily-records"
FIELDS = ("calories", "carbs_g", "protein_g", "fiber_g", "fat", "sugar", "salt")
RICE = {"name": "米饭", "amount": "一碗"}
UNKNOWN = "泽芙星云试验餐"


@pytest.fixture
def meals(user):
    return f"{DAILY}/{read(user, DAILY + '/today')['record']['id']}/meals"


def lunch(*foods):
    return {"meal_type": "lunch", "foods": list(foods)}


def save(client, path, *foods):
    row = ok(client.post(path, json=lunch(*foods)))
    return f"{API}/meals/{row['id']}"


def saved(client, path):
    (meal,) = read(client, path)["meals"]
    return meal["foods"]


def number(value):
    assert type(value) in (int, float) and math.isfinite(value) and value >= 0, value


def check_food(food, submitted):
    assert food["name"] == submitted["name"]
    assert food["amount"] == (submitted.get("amount") or "").strip()
    if "food_id" in food:
        assert isinstance(food["food_id"], str) and food["food_id"].strip()
    estimate = food["estimate"]
    assert estimate["status"] in {
        "matched",
        "ambiguous",
        "unknown",
        "need_amount",
        "manual",
    }
    assert estimate["method"] in {
        "exact",
        "alias",
        "fuzzy",
        "selected",
        "none",
        "manual",
    }
    for key in ("label", "source", "portion_note", "message"):
        assert isinstance(estimate[key], str)
    if estimate["grams"] is not None:
        number(estimate["grams"])
    present = food.keys() & set(FIELDS)
    manual = {k for k in FIELDS if submitted.get(k) not in (None, "")}
    for key in present:
        number(food[key])
    for key in manual:
        assert food[key] == submitted[key]
    for key, expected in (
        ("filled", present - manual),
        ("missing", set(FIELDS) - present),
    ):
        assert isinstance(estimate[key], list)
        assert sorted(estimate[key]) == sorted(expected), (key, food, submitted)
    if estimate["status"] == "matched":
        assert estimate["grams"] > 0
        assert estimate["source"].strip() and estimate["label"].strip()
        assert estimate["message"].strip() or estimate["portion_note"].strip()
    else:
        assert not estimate["filled"]
    return estimate


def resolve(client, submitted):
    result = ok(client.post(RESOLVE, json=submitted))
    check_food(result["food"], submitted)
    assert isinstance(result["candidates"], list)
    return result["food"], result["candidates"]


def preview(client, submitted):
    return resolve(client, submitted)[0]


def check_scale(first, second, factor):
    assert second["estimate"]["grams"] == pytest.approx(
        first["estimate"]["grams"] * factor
    )
    fields = set(first["estimate"]["filled"])
    assert fields == set(second["estimate"]["filled"])
    assert "calories" in fields and first["calories"] > 0
    for key in fields:
        assert second[key] == pytest.approx(first[key] * factor, abs=0.02), key


@pytest.mark.parametrize("role", ["anonymous", "admin", "unconsented", "withdrawn"])
def test_resolve_requires_user_and_health_consent(app, role):
    if role == "anonymous":
        client, code = app.test_client(), 40101
    elif role == "admin":
        client, code = app.test_client(), 40301
        credentials = {"username": "review-admin", "password": "review-admin"}
        token = ok(client.post(API + "/auth/admin-login", json=credentials))["token"]
        client.environ_base["HTTP_AUTHORIZATION"] = "Bearer " + token
    else:
        client, code = login(app, role, consent=role == "withdrawn"), 40303
        if role == "withdrawn":
            ok(client.post(CONSENT + "/withdraw", json={"confirmation": "撤回授权"}))
    denied(client.post(RESOLVE, json=RICE), (code // 100,), code)


def test_other_user_cannot_access_meals_or_energy(app, user, meals):
    other = login(app, "bob")
    original = overview(other)["energy"]
    path = save(user, meals, RICE)
    for response in (
        other.get(meals),
        other.post(meals, json=lunch(RICE)),
        other.put(path, json=lunch(RICE | {"calories": 0})),
        other.delete(path),
    ):
        denied(response, (404,))
    assert saved(user, meals) == [preview(user, RICE)]
    assert overview(other)["energy"] == original


@pytest.mark.parametrize(
    "name", ["米饭", "苹果", "鸡蛋", "牛奶", "鸡胸肉", "西红柿", "香蕉", "燕麦片"]
)
def test_known_food_scales_without_assuming_database_values(user, name):
    small, large = [
        preview(user, {"name": name, "amount": f"{g}g"}) for g in (100, 200)
    ]
    for food in (small, large):
        assert food["estimate"]["status"] == "matched"
        assert food["estimate"]["method"] in {"exact", "alias"}
    assert small["estimate"]["grams"] == 100
    check_scale(small, large, 2)


def test_rice_calories_preview_save_and_resize(user, meals):
    small = RICE | {"amount": "100g"}
    large = RICE | {"amount": "150g"}

    def check_rice(submitted, grams, kcal):
        food = preview(user, submitted)
        assert food["estimate"]["grams"] == grams
        assert food["calories"] == kcal
        assert saved(user, meals) == [food]
        assert overview(user)["energy"]["intake_kcal"] == kcal

    path = save(user, meals, small)
    check_rice(small, 100, 130)
    ok(user.put(path, json=lunch(large)))
    check_rice(large, 150, 195)


def test_bowl_and_grams_agree_and_preview_is_read_only(user, meals):
    before = read(user, meals)
    energy = overview(user)["energy"]
    bowl = preview(user, RICE)
    assert bowl["estimate"]["portion_note"].strip()
    assert bowl["estimate"]["status"] == "matched"
    grams = bowl["estimate"]["grams"]
    assert (grams, bowl["calories"]) == (150, 195)
    assert set(bowl["estimate"]["filled"]) == set(FIELDS)
    equivalent = preview(user, RICE | {"amount": f"{grams:g}g"})
    check_scale(bowl, equivalent, 1)
    assert read(user, meals) == before
    assert overview(user)["energy"] == energy


@pytest.mark.parametrize(
    "submitted",
    [
        {"name": "米饭"},
        {"name": "米饭", "amount": ""},
        {"name": "米饭", "amount": "  "},
        {"name": "米饭", "amount": "-100g"},
        {"name": "米饭", "amount": "0g"},
        {"name": "米饭", "amount": "一小撮"},
    ],
)
def test_no_default_portion(user, meals, submitted):
    food = preview(user, submitted)
    assert food["estimate"]["status"] == "need_amount"
    assert food["estimate"]["grams"] is None
    save(user, meals, submitted)
    assert saved(user, meals) == [food]
    energy = overview(user)["energy"]
    assert energy["missing_meal_calories"] and energy["intake_kcal"] is None


def test_empty_nutrients_allow_estimation_but_explicit_zero_wins(user, meals):
    submitted = RICE | {"calories": None, "fat": "", "protein_g": 0}
    food = preview(user, submitted)
    assert food == preview(user, RICE | {"protein_g": 0})
    assert food["calories"] == 195 and food["fat"] > 0
    save(user, meals, submitted)
    assert saved(user, meals) == [food]


def test_unknown_blank_fields_and_manual_only(user, meals):
    unknown = {"name": UNKNOWN, "amount": "100g", "salt": None, "fat": "", "sugar": 0}
    manual = RICE | {"manual_only": True, "calories": 0, "fat": 1.5}
    for submitted, status, method in (
        (unknown, "unknown", "none"),
        (manual, "manual", "manual"),
    ):
        food, candidates = resolve(user, submitted)
        assert candidates == []
        assert (food["estimate"]["status"], food["estimate"]["method"]) == (
            status,
            method,
        )
        assert "food_id" not in food
    save(user, meals, unknown, manual)
    for food, submitted in zip(saved(user, meals), (unknown, manual), strict=True):
        check_food(food, submitted)
        assert food == preview(user, submitted)


def test_fuzzy_requires_explicit_selection_before_calculating(user, meals):
    submitted = {"name": "米饭饭", "amount": "100g"}
    food, candidates = resolve(user, submitted)
    assert food["estimate"]["status"] == "ambiguous"
    assert food["estimate"]["method"] == "fuzzy"
    assert candidates and "food_id" not in food
    assert len({c["food_id"] for c in candidates}) == len(candidates)
    for item in candidates:
        for key in ("food_id", "name", "source"):
            assert isinstance(item[key], str) and item[key].strip()
        assert isinstance(item["portions"], dict)
        for unit, grams in item["portions"].items():
            assert unit.strip()
            number(grams)
            assert grams > 0
        for key in FIELDS:
            if item["per100"][key] is not None:
                number(item["per100"][key])
    path = save(user, meals, submitted)
    assert saved(user, meals) == [food]
    chosen = candidates[0]
    assert chosen["per100"]["calories"] == 130
    assert chosen["portions"]["碗"] == 150
    exact = preview(user, submitted | {"name": chosen["name"]})
    assert exact["estimate"]["method"] == "exact"
    assert exact["food_id"] == chosen["food_id"] == preview(user, RICE)["food_id"]
    selected = submitted | {"food_id": chosen["food_id"]}
    confirmed = preview(user, selected)
    assert confirmed["food_id"] == chosen["food_id"]
    assert confirmed["estimate"]["method"] == "selected"
    assert confirmed["estimate"]["status"] == "matched"
    assert confirmed["estimate"]["grams"] == 100
    for key in FIELDS:
        if chosen["per100"][key] is not None:
            assert confirmed[key] == pytest.approx(chosen["per100"][key], abs=0.01)
    ok(user.put(path, json=lunch(selected)))
    assert saved(user, meals) == [confirmed]
    resized = selected | {"amount": "一碗", "sugar": 0}
    ok(user.put(path, json=lunch(resized)))
    (updated,) = saved(user, meals)
    assert updated == preview(user, resized)
    assert updated["estimate"]["method"] == "selected"
    assert updated["calories"] == 195 and updated["sugar"] == 0
    assert overview(user)["energy"]["intake_kcal"] == 195
    renamed = {"name": UNKNOWN, "amount": "100g"}
    ok(user.put(path, json=lunch(renamed)))
    assert saved(user, meals) == [preview(user, renamed)]
    assert saved(user, meals)[0]["estimate"]["status"] == "unknown"


@pytest.mark.parametrize("key", FIELDS)
def test_zero_override_and_clear_to_recalculate(user, meals, key):
    original = RICE | {key: 0}
    expected = preview(user, original)
    path = save(user, meals, original)
    assert saved(user, meals) == [expected]
    assert expected["estimate"]["filled"]
    ok(user.put(path, json=lunch(RICE)))
    assert saved(user, meals) == [preview(user, RICE)]


@pytest.mark.parametrize(
    "bad",
    [{k: -1} for k in FIELDS]
    + [
        {"name": None},
        {"name": "  "},
        {"amount": None},
        {"fat": "NaN"},
        {"sugar": True},
        {"food_id": "no-such-id"},
        {"manual_only": True, "salt": -1},
    ],
)
def test_invalid_second_food_rejected_atomically(user, meals, bad):
    path = save(user, meals, RICE)
    before = read(user, meals)
    energy = overview(user)["energy"]
    invalid = RICE | bad
    denied(user.post(RESOLVE, json=invalid))
    payload = lunch({"name": "苹果", "amount": "100g"}, invalid)
    denied(user.post(meals, json=payload))
    denied(user.put(path, json=payload))
    assert read(user, meals) == before
    assert overview(user)["energy"] == energy


def confirmation(client):
    return {
        "date": day(),
        "baseline_kcal": 2000,
        "complete": True,
        "meal_revision": overview(client)["energy"]["meal_revision"],
    }


def test_multi_food_edit_preserves_overrides_and_invalidates_confirmation(user, meals):
    rice = {"name": "米饭", "amount": "100g", "protein_g": 7.5, "salt": 0}
    apple = {"name": "苹果", "amount": "100g"}
    path = save(user, meals, rice, apple)
    first, second = saved(user, meals)
    assert [first, second] == [preview(user, rice), preview(user, apple)]
    calories = first["calories"] + second["calories"]
    summary = read(user, meals)["summary"]
    assert read(user, DAILY + "/today")["nutrition"] == summary
    assert summary["calories"] == pytest.approx(calories, abs=0.5)
    energy = overview(user)["energy"]
    assert energy["intake_kcal"] == pytest.approx(calories, abs=0.1)
    for key in FIELDS[1:]:
        if key in first and key in second:
            assert energy[key] == pytest.approx(first[key] + second[key], abs=0.1)
        else:
            assert energy[key] is None
    old = confirmation(user)
    ok(user.put(ENERGY, json=old))
    assert overview(user)["energy"]["deficit_kcal"] == pytest.approx(
        2000 - calories, abs=0.1
    )

    # 编辑只回传用户输入，额外覆盖一项原先由服务端估算的值。
    manual = {
        k: first[k]
        for k in FIELDS
        if k in first and k not in first["estimate"]["filled"]
    }
    assert manual == {"protein_g": 7.5, "salt": 0}
    edited = {"name": first["name"], "amount": "200g", **manual}
    changed_apple = apple | {"calories": 0}
    ok(user.put(path, json=lunch(edited, changed_apple)))
    changed, fruit = saved(user, meals)
    assert [changed, fruit] == [preview(user, edited), preview(user, changed_apple)]
    check_scale(first, changed, 2)
    current = overview(user)["energy"]
    assert current["intake_kcal"] == pytest.approx(changed["calories"], abs=0.1)
    assert not current["complete"] and current["deficit_kcal"] is None
    denied(user.put(ENERGY, json=old), (409,))
    ok(user.put(ENERGY, json=confirmation(user)))
    assert overview(user)["energy"]["complete"]
    ok(user.delete(path))
    assert read(user, meals)["meals"] == []
    assert read(user, DAILY + "/today")["nutrition"]["calories"] == 0
    assert not overview(user)["energy"]["complete"]


def test_missing_is_not_zero_for_ledger(user, meals):
    partial = {"name": UNKNOWN, "amount": "一份", "protein_g": 4}
    known = RICE | {"protein_g": 10, "fiber_g": 2}
    path = save(user, meals, known, partial)
    energy = overview(user)["energy"]
    assert energy["fiber_g"] is None and energy["protein_g"] == 14
    assert energy["missing_meal_calories"] and energy["intake_kcal"] is None
    assert energy["deficit_kcal"] is None
    denied(user.put(ENERGY, json=confirmation(user)))
    ok(user.put(path, json=lunch(known, partial | {"calories": 0, "fiber_g": 0})))
    ok(user.put(ENERGY, json=confirmation(user)))
    energy = overview(user)["energy"]
    assert energy["complete"] and energy["fiber_g"] == 2
    assert energy["intake_kcal"] == pytest.approx(
        preview(user, known)["calories"], abs=0.1
    )
    assert energy["deficit_kcal"] == pytest.approx(
        2000 - energy["intake_kcal"], abs=0.1
    )


def test_historical_snapshot_survives_later_edits_and_previews(user, meals):
    record = ok(user.post(DAILY, json={"date": day(1)}))["record"]
    past = f"{DAILY}/{record['id']}/meals"
    old = RICE | {"fat": 0, "sugar": 3}
    save(user, past, old)
    snapshot = read(user, past)
    assert snapshot["meals"][0]["foods"] == [preview(user, old)]
    energy = overview(user, ago=1)["energy"]
    assert energy["intake_kcal"] == pytest.approx(
        preview(user, old)["calories"], abs=0.1
    )
    path = save(user, meals, RICE)
    changed = RICE | {"amount": "300g", "calories": 17}
    ok(user.put(path, json=lunch(changed)))
    assert saved(user, meals) == [preview(user, changed)]
    assert read(user, past) == snapshot
    assert read(user, DAILY, date=day(1))["nutrition"] == snapshot["summary"]
    assert overview(user, ago=1)["energy"] == energy
