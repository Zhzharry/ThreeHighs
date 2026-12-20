"""单种食物的份量换算，不推测缺失的数量、每份重量或密度。"""

import math
import re
from fractions import Fraction

_MAX_GRAMS = 10_000
_WEIGHT = {"克": 1, "g": 1, "千克": 1000, "公斤": 1000, "kg": 1000, "斤": 500, "两": 50}
_VOLUME = {"毫升": 1, "ml": 1, "升": 1000, "l": 1000}
# 只折叠全角 ASCII，避免把上标、带圈数字等兼容字符误读为普通数字。
_NARROW = str.maketrans({code: code - 0xFEE0 for code in range(0xFF01, 0xFF5F)})
_DIGITS = str.maketrans("零〇一二两三四五六七八九", "001223456789")
_AMOUNT = re.compile(
    r"(?P<count>半|[0-9]+\s*/\s*[0-9]+|[0-9]+(?:\.[0-9]+)?|\.[0-9]+"
    r"|[零〇一二两三四五六七八九十百千万]+(?:点[零〇一二三四五六七八九]+)?)\s*"
    r"(?P<unit>千克|公斤|kg|克|g|斤|两|毫升|ml|升|l|"
    r"[碗个片份杯勺根只块枚条颗粒串袋包盒瓶罐盘碟张瓣把支段棒匙]|汤匙|茶匙|汤勺|小勺|大勺)\s*"
    r"(?P<half>半)?"
)
_INVALID = "请填写单一、明确的正数份量，例如 150 克。"


def _chinese_integer(text: str) -> int:
    """按位解析中文整数，省略位值的“一百五”等写法不猜测。"""
    if len(text) == 1 and text.isdigit():
        return int(text)
    if text.startswith("十"):
        text = "1" + text
    for unit, scale in (("万", 10000), ("千", 1000), ("百", 100), ("十", 10)):
        if unit not in text:
            continue
        digit, _, tail = text.partition(unit)
        if len(digit) != 1 or digit not in "123456789":
            raise ValueError
        value = int(digit) * scale
        if not tail:
            return value
        remainder = _chinese_integer(tail.removeprefix("0"))
        if not 0 < remainder < scale or tail.startswith("0") != (remainder < scale // 10):
            raise ValueError
        return value + remainder
    raise ValueError


def _quantity(count: str, half: bool) -> Fraction:
    if count == "半":
        value = Fraction(1, 2)
    elif count[0].isascii():
        value = Fraction("".join(count.split()))
    else:
        whole, _, decimal = count.translate(_DIGITS).partition("点")
        value = Fraction(_chinese_integer(whole))
        if decimal:
            value += Fraction(int(decimal), 10 ** len(decimal))
    if half:
        # “一碗半”只允许整数后再加半，拒绝“半碗半”“1.5个半”等组合。
        if not value or any(mark in count for mark in ("半", ".", "点", "/")):
            raise ValueError
        value += Fraction(1, 2)
    return value


def parse_amount(amount: str, portions: dict[str, float]) -> tuple[float | None, str]:
    """返回克数及换算说明。无法确定时返回 None 和可直接展示的填写提示。"""
    if not isinstance(amount, str) or not amount.strip():
        return None, "请填写份量，例如 150 克。"
    if len(amount) > 128:
        return None, _INVALID
    match = _AMOUNT.fullmatch(amount.strip().translate(_NARROW).lower())
    if not match:
        return None, _INVALID
    try:
        count = _quantity(match["count"], bool(match["half"]))
    except (ValueError, ZeroDivisionError):
        return None, _INVALID
    if count <= 0:
        return None, _INVALID

    unit = match["unit"]
    if unit in _WEIGHT:
        grams = count * _WEIGHT[unit]
        note = ""
    else:
        key = "毫升" if unit in _VOLUME else unit
        factor = portions.get(key) if isinstance(portions, dict) else None
        if (
            type(factor) not in (int, float)
            or factor <= 0
            or factor > _MAX_GRAMS
            or not math.isfinite(factor)
        ):
            return None, f"暂无该食物每{key}的重量资料，请直接填写克数，例如 150 克。"
        # 保留分数与十进制换算值的精度，先校验上限，再转为接口需要的浮点数。
        grams = count * _VOLUME.get(unit, 1) * Fraction(str(factor))
        note = f"按该食物每{key}约 {factor:g} 克估算，"

    if grams > _MAX_GRAMS:
        return None, "份量不能超过 10000 克，请核对数量和单位。"
    result = float(grams)
    if result == 0:
        return None, _INVALID
    return result, f"{note}折合 {result:.10g} 克。"
