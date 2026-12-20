"""Pure portion conversions using synthetic, per-food measurements."""

import pytest
from app.services.portion import parse_amount


@pytest.mark.parametrize(("amount", "expected"), [
    ("150克", 150), ("  １５０　Ｇ ", 150), ("０．５Ｋｇ", 500), ("半公斤", 500),
    ("1.25 千克", 1250), ("半斤", 250), ("一斤半", 750), ("三两", 150),
    ("一两", 50), ("十二克", 12), ("两百五十克", 250), ("一千零五克", 1005),
    ("零点五公斤", 500), ("一万克", 10000), ("10kg", 10000), ("1/4斤", 125),
])
def test_weight_needs_no_food_data(amount, expected):
    grams, note = parse_amount(amount, {"克": 500, "斤": 3})
    assert grams == expected
    assert "克" in note


@pytest.mark.parametrize(("amount", "unit", "expected"), [
    ("半碗", "碗", 75), ("一碗半", "碗", 225), ("1 碗 半", "碗", 225),
    ("1.5个", "个", 225), ("两个", "个", 300), ("2片", "片", 300),
    ("1/2份", "份", 75), ("１　／　３份", "份", 50), ("一杯", "杯", 150),
    ("半勺", "勺", 75), ("三根", "根", 450), ("一只半", "只", 225),
    ("2汤匙", "汤匙", 300),
])
def test_uses_only_this_food_and_unit(amount, unit, expected):
    grams, note = parse_amount(amount, {unit: 150, "盒": 50})
    assert grams == expected
    assert unit in note and "150" in note and "估算" in note
    grams, note = parse_amount(amount, {"盒": 50})
    assert grams is None and "克" in note


@pytest.mark.parametrize(("amount", "expected"), [
    ("200毫升", 206), ("２５０ｍＬ", 257.5), ("半升", 515), ("1 L", 1030),
    ("1.5升", 1545), ("１／４Ｌ", 257.5),
])
def test_volume_requires_food_specific_grams_per_ml(amount, expected):
    assert parse_amount(amount, {"毫升": 1.03})[0] == expected
    grams, note = parse_amount(amount, {"ml": 1, "升": 1000, "杯": 250})
    assert grams is None and "克" in note


@pytest.mark.parametrize("amount", [
    "", "  ", None, 1, "一", "碗", "克", "150", "少许", "约1碗", "米饭一碗",
    "0克", "零碗", "负一斤", "-2个", "－１碗", "+1克", "1-2碗", "1～2克",
    "一两碗", "两三个", "一百五克", "1 2克", "一斤二两", "1kg500g", "1碗(150克)",
    "1碗+半碗", "1碗/份", "半碗半", "1.5个半", "1/2个半", "0个半", "1/0份",
    "1//2碗", "1e3克", "NaNg", "inf克", "²克", "1mg", "10000.00000000000001g",
    "一万零一克", "21斤", "67碗", "10升", "9" * 5000 + "克",
])
def test_no_guess_for_invalid_ambiguous_or_excessive_amounts(amount):
    grams, note = parse_amount(amount, {"碗": 150, "个": 50, "份": 120, "毫升": 1.03})
    assert grams is None and "克" in note


@pytest.mark.parametrize("factor", [
    0, -1, True, "150", None, float("nan"), float("inf"), 10**500, 1e-320,
])
def test_invalid_or_underflowing_conversion(factor):
    grams, note = parse_amount("0.00001碗", {"碗": factor})
    assert grams is None and "克" in note
