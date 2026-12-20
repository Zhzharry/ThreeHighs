"""Local, versioned food composition catalogue. Uncertain names require a user's choice."""

import csv
import gzip
import json
import re
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from difflib import SequenceMatcher
from functools import lru_cache
from pathlib import Path
from unicodedata import normalize

from app.models import FoodItem
from app.repositories.reference_repository import FOOD_NUTRIENT_COLUMNS
from app.services.portion import parse_amount

DATA = Path(__file__).resolve().parents[1] / "data"
FIELDS = tuple(FOOD_NUTRIENT_COLUMNS)
MAX_VALUE = Decimal("999999.99")
VERSION = "2024-TFND+SR2018+FNDDS21-23/v1"
TW_NAMES = {
    "R2400201": ["馒头", "白面馒头", "大馒头", "馍馍"],
    "R2201501": ["饺子", "水饺", "煮饺子", "白菜水饺", "熟水饺", "卷心菜水饺"],
    "R3000101": ["炸油条"],
    "B0400301": ["紫心甘薯", "紫薯", "紫心地瓜"],
    "R4700401": ["豆皮", "腐皮"],
    "R2900101": ["烧麦", "烧卖"],
    "I0110101": ["肥牛卷", "肥牛片", "肥牛"],
    "O0700101": ["无糖美式咖啡", "无糖美式"],
    "O0702001": ["微糖珍珠奶茶"],
    "K01121": ["茶叶蛋"],
    "K01201": ["卤蛋"],
    "R0300201": ["饭团"],
    "R2800101": ["韭菜盒"],
    "K0213101": ["皮蛋", "松花蛋"],
    "Q2104201": ["无糖豆花", "原味豆花"],
    "R4700203": ["小方豆腐干", "豆腐干", "豆干"],
    "O0702201": ["全糖珍珠奶茶"],
    "O0702101": ["半糖珍珠奶茶"],
    "R2400601": ["红糖馒头"],
    "R4700202": ["五香豆腐干"],
}


# These labels need a preparation/sweetening choice even if an alias is an exact hit.
VARIANTS = {
    "鸡蛋面": ("168926", "169755"),
    "鸡蛋面条": ("168926", "169755"),
    "面条": ("2708352", "A0351101"),
    "米粉": ("168914", "169742", "169714"),
    "荞麦面": ("168907", "168906"),
    "意面": ("168928", "168927"),
    "意大利面": ("168928", "168927"),
    "无花果": ("173021", "174665"),
    "豆浆": ("2705405", "2705404"),
    "豆奶": ("2705405", "2705404"),
    "黄豆": ("174270", "174271"),
    "蛋白粉": ("173180", "173177", "173181", "174276"),
    "珍珠奶茶": ("O0702001", "O0702101", "O0702201"),
    "奶茶": ("O0701501", "O0701701", "O0701801", "O0701901", "O0701601"),
    "牛肉面": ("2709154", "2708802"),
    "肉包子": ("R2300901", "R2300801"),
    "美式咖啡": ("O0700101", "171890"),
    "无糖可乐": ("2710542", "O0600201"),
    "零度可乐": ("2710542", "O0600201"),
    "零糖可乐": ("2710542", "O0600201"),
    "0糖可乐": ("2710542", "O0600201"),
    "豆腐脑": ("Q2104201", "172449"),
}
# Hints only. Misspellings must never trigger an automatic entry.
HINTS = {
    "混沌": "2709160",
    "平果": "171688",
    "萍果": "171688",
    "苹菓": "171688",
    "苹国": "171688",
    "米反": "169757",
    "鸡旦": "173424",
    "鸡蛋儿": "173424",
    "香焦": "173944",
    "西兰华": "170379",
    "西蓝华": "170379",
    "鸡胸揉": "171077",
    "鸡凶肉": "171077",
    "牛乃": "171265",
    "番茄炒旦": "dish-tomatoegg",
}


def key(text):
    return re.sub(r"\s+", "", normalize("NFKC", text).casefold())


def rounded(value, places="0.01"):
    return float(Decimal(str(value)).quantize(Decimal(places), rounding=ROUND_HALF_UP))


def per100(row):
    values = {k: float(row[k]) if row.get(k) else None for k in FIELDS}
    if row.get("sodium_mg"):
        values["salt"] = float(Decimal(row["sodium_mg"]) / 400)
    # Independently analysed fields can conflict. Don't turn an impossible pair into a zero.
    if (
        values["sugar"] is not None
        and values["carbs_g"] is not None
        and values["sugar"] > values["carbs_g"] + 0.1
    ):
        values["sugar"] = None
        if values["carbs_g"] == 0:
            values["carbs_g"] = None
    return values


def packet(fid, name, source, nutrients, portions, detail=""):
    return dict(
        food_id=fid,
        name=name,
        source=source,
        per100=nutrients,
        portions=portions,
        detail=detail,
    )


def _tokens(s):
    if s.isascii():
        return set(re.findall("[a-z0-9]+", s))
    return {c for c in s if "\u3400" <= c <= "\u9fff"}


class Catalogue:
    def __init__(self):
        self.items = {}
        self.aliases = defaultdict(list)
        self.postings = defaultdict(set)
        self.priority = {}
        self.names = defaultdict(list)
        self._load()

    def add(self, row, aliases, rank):
        fid = row["food_id"]
        if fid in self.items:
            raise ValueError("重复食物编号 " + fid)
        self.items[fid] = row
        self.priority[fid] = rank
        for name in [row["name"], *aliases]:
            s = key(name)
            if not s or s in self.names[fid]:
                continue
            self.names[fid].append(s)
            self.aliases[s].append(fid)
            for token in _tokens(name.casefold()):
                self.postings[token].add(fid)

    def _load(self):
        measures = json.loads((DATA / "usda_measures.json").read_text("utf8"))
        for fid, units in json.loads(
            (DATA / "portions.json").read_text("utf8")
        ).items():
            measures.setdefault(fid, {}).update(units)
        cn = {}
        for path in sorted(DATA.glob("*.tsv")):
            for fid, name, aliases in csv.reader(
                path.read_text("utf-8-sig").splitlines(), delimiter="\t"
            ):
                if fid in cn:
                    raise ValueError("重复中文映射 " + fid)
                cn[fid] = (name, aliases.split("|"))
        with gzip.open(DATA / "usda.csv.gz", "rt", encoding="utf8") as fp:
            for r in csv.DictReader(fp):
                fid, desc = r["id"], r["desc"]
                name, aliases = cn.get(fid, (desc, []))
                source = (
                    "USDA "
                    + ("SR Legacy" if r["db"] == "SR" else "FNDDS")
                    + " · "
                    + fid
                )
                self.add(
                    packet(fid, name, source, per100(r), measures.get(fid, {}), desc),
                    [*aliases, desc],
                    0 if fid in cn else 3,
                )
        with (DATA / "tfnd.csv").open(encoding="utf8") as fp:
            for r in csv.DictReader(fp):
                fid = r["id"]
                self.add(
                    packet(
                        fid,
                        r["name"],
                        "TFND 2024 · " + fid,
                        per100(r),
                        measures.get(fid, {}),
                    ),
                    [r["original"], *TW_NAMES.get(fid, [])],
                    1,
                )
        for code, label, aliases, weight, recipe, portions in json.loads(
            (DATA / "recipes.json").read_text("utf8")
        ):
            values = {}
            for k in FIELDS:
                pairs = [
                    (self.items[fid]["per100"][k], grams)
                    for fid, grams in recipe.items()
                ]
                values[k] = (
                    float(
                        sum(Decimal(str(v)) * Decimal(str(g)) for v, g in pairs)
                        / weight
                    )
                    if all(v is not None for v, _ in pairs)
                    else None
                )
            detail = "、".join(
                f"{self.items[fid]['name']} {grams}g" for fid, grams in recipe.items()
            )
            self.add(
                packet(
                    "dish-" + code,
                    label,
                    "USDA 食材 · 示例配方",
                    values,
                    portions,
                    f"成品约 {weight}g，原料含{detail}",
                ),
                aliases.split("|"),
                0,
            )

    def related(self, name, limit=6):
        needle = key(name)
        # Normalise conversational modifiers for suggestions only, never for automatic fills.
        needle = re.sub(
            r"^(?:自己|家里|刚刚)?(?:蒸|煮|做|买|炒|买来|吃)的(?=..)", "", needle
        )
        needle = needle.replace("西蓝花", "西兰花")
        if needle.startswith("烫") and len(needle) > 2:
            needle = "水煮" + needle[1:]
        ids = set()
        for token in _tokens(normalize("NFKC", name).casefold()):
            ids.update(self.postings.get(token, ()))
        if needle.isascii() and len(needle) >= 3 and not ids:
            ids = {
                fid
                for fid, names in self.names.items()
                if any(needle in n for n in names)
            }
        matches = []
        for fid in ids:
            score = max((similarity(needle, s) for s in self.names[fid]), default=0)
            if score:
                matches.append((-score, self.priority[fid], fid))
        return [self.items[fid] for _, _, fid in sorted(matches)[:limit]]


def similarity(q, s):
    if not q or not s:
        return 0
    if q == s:
        return 1
    if q in s:
        return 0.76 + 0.19 * len(q) / len(s) + 0.025 * s.startswith(q)
    if len(s) > 1 and s in q and len(s) * 2 >= len(q):
        return 0.65 + 0.3 * len(s) / len(q)
    if min(len(q), len(s)) < 2 or abs(len(q) - len(s)) > 2 or len(q) > 45:
        return 0
    if len(set(q).intersection(s)) < 2:
        return 0
    score = SequenceMatcher(None, q, s, autojunk=False).ratio()
    return score if score >= 0.65 else 0


@lru_cache(maxsize=1)
def catalogue():
    return Catalogue()


def _local(food):
    values = {
        k: float(v) if (v := getattr(food, col)) is not None else None
        for k, col in FOOD_NUTRIENT_COLUMNS.items()
    }
    if key(food.unit or "") not in ("100g", "100克") or not any(
        v is not None for v in values.values()
    ):
        return None
    # Exclude the two unverified fixtures in legacy demo installations.
    if (food.id, food.name, values["calories"]) in (
        (10001, "糙米饭", 116),
        (10002, "燕麦粥", 68),
    ) and all(values[k] is None for k in ("protein_g", "carbs_g", "fiber_g")):
        return None
    return packet(
        "local-" + str(food.id), food.name, f"自建食物库 · {food.id}", values, {}
    )


def custom_entries():
    return [c for row in FoodItem.query.order_by(FoodItem.id) if (c := _local(row))]


def lookup(name, selected, custom):
    data = catalogue()
    q = key(name)
    if selected:
        choice = data.items.get(selected) or next(
            (r for r in custom if r["food_id"] == selected), None
        )
        if not choice:
            raise ValueError("已选食物不存在或无法换算，请重新选择")
        if q not in data.names.get(selected, ()) and q != key(choice["name"]):
            _, _, offered = lookup(name, "", custom)
            if not any(item["food_id"] == selected for item in offered):
                raise ValueError("食物名称与已选项不符，请重新匹配")
        return choice, "selected", [choice]
    exact = data.aliases.get(q, ())
    choices = [r for r in custom if q == key(r["name"])]
    if q in VARIANTS:
        choices.extend(data.items[fid] for fid in VARIANTS[q])
    elif exact:
        rank = min(data.priority[fid] for fid in exact)
        choices.extend(data.items[fid] for fid in exact if data.priority[fid] == rank)
    if len(choices) == 1:
        choice = choices[0]
        return choice, "exact" if q == key(choice["name"]) else "alias", choices
    if not choices:
        choices = data.related(name)
        if q in HINTS:
            hint = data.items[HINTS[q]]
            choices = [hint] + [c for c in choices if c is not hint]
        local = [(similarity(q, key(r["name"])), r) for r in custom]
        choices = [r for score, r in sorted(local, key=lambda x: -x[0]) if score][
            :2
        ] + choices
    if q.startswith(("无糖", "零糖", "0糖", "零度")):
        choices = [
            c
            for c in choices
            if any(
                s in c["name"]
                for s in ("未加糖", "无糖", "零糖", "未加甜味剂", "低热量", "0糖")
            )
        ]
    return None, "fuzzy" if choices else "none", choices[:6]


def text_field(raw, field, maximum):
    if (
        not isinstance(raw, str)
        or len(raw) > maximum
        or re.search(r"[\x00-\x1f\ud800-\udfff]", raw)
    ):
        raise ValueError(f"{field}应为不超过 {maximum} 字的文本")
    return raw.strip()


def validate_food(raw):
    if not isinstance(raw, dict):
        raise ValueError("食物必须为对象")
    name = text_field(raw.get("name"), "食物名称", 150)
    amount = text_field(raw.get("amount", ""), "份量", 128)
    if not key(name):
        raise ValueError("请输入食物名称")
    if not isinstance(raw.get("manual_only", False), bool):
        raise ValueError("手动开关必须为布尔值")
    selected = text_field(
        "" if raw.get("food_id") is None else raw["food_id"], "食物编号", 60
    )
    food = {"name": name, "amount": amount}
    for k in FIELDS:
        v = raw.get(k)
        if v is None or (isinstance(v, str) and not v.strip()):
            continue
        try:
            val = Decimal(str(v))
            if val.is_finite() and 0 <= val <= MAX_VALUE:
                food[k] = float(val)
                continue
        except (InvalidOperation, ValueError, OverflowError):
            pass
        raise ValueError(f"{k} 必须是有效的非负数")
    return food, selected


def resolve(raw, custom=None):
    food, selected = validate_food(raw)
    method, status, candidates = "manual", "manual", []
    grams, note, entry = None, "", None
    message = "仅保留手动填写的数值。"
    filled = []
    if raw.get("manual_only"):
        food["manual_only"] = True
    else:
        entry, method, candidates = lookup(
            food["name"], selected, custom_entries() if custom is None else custom
        )
        if entry is None:
            status = "ambiguous" if candidates else "unknown"
            message = (
                "请从相近食物中选择，确认前只保留手填值。"
                if candidates
                else "没有找到可靠匹配，可按标签手填或换用食材名称。"
            )
        else:
            food["food_id"] = entry["food_id"]
            grams, note = parse_amount(food["amount"], entry["portions"])
            if grams is None:
                status, message = "need_amount", note
            else:
                status = "matched"
                for k, v in entry["per100"].items():
                    if k not in food and v is not None:
                        value = Decimal(str(v)) * Decimal(str(grams)) / 100
                        if value > MAX_VALUE:
                            raise ValueError("该份量的营养值过大，请核对")
                        food[k] = rounded(value, "0.0001" if k == "salt" else "0.01")
                        filled.append(k)
                message = "按可食部分估算，手填值优先。"
                if entry["food_id"].startswith("dish-"):
                    message = entry["detail"] + "。按示例配方估算，实际油盐可能不同。"
    if grams and "每" in note:
        note += "餐具和大小有差异，称重更准。"
    missing = [k for k in FIELDS if k not in food]
    if missing and status == "matched":
        message += "资料未提供的项目留空，可按标签补录。"
    food["estimate"] = dict(
        status=status,
        method=method,
        label=entry["name"] if entry else "",
        source=entry["source"] if entry else "",
        grams=grams,
        portion_note=note,
        filled=filled,
        missing=missing,
        message=message,
        version=VERSION,
    )
    return {"food": food, "candidates": candidates}


def summarize(items):
    """Per-field known subtotals. Missing components never qualify as a complete day."""
    result = {"food_count": len(items), "missing": [], "estimated": []}
    for field in FIELDS:
        values = []
        for item in items:
            if not isinstance(item, dict) or item.get(field) is None:
                continue
            try:
                value = Decimal(str(item[field]))
                if value.is_finite() and 0 <= value <= MAX_VALUE:
                    values.append(value)
                    info = item.get("estimate")
                    if (
                        isinstance(info, dict)
                        and field in (info.get("filled") or [])
                        and field not in result["estimated"]
                    ):
                        result["estimated"].append(field)
            except InvalidOperation:
                continue
        if not items or len(values) != len(items):
            result["missing"].append(field)
        result[field] = (
            rounded(sum(values), "0.0001" if field == "salt" else "0.01")
            if values or not items
            else None
        )
    return result


def retain_unchanged(previous, edited):
    """Keep an unchanged custom item's original values when another row was edited."""

    def identity(item):
        info = item.get("estimate") or {}
        auto = info.get("filled") or []
        return (
            item.get("food_id"),
            item.get("name"),
            item.get("amount"),
            tuple(item.get(k) if k not in auto else None for k in FIELDS),
        )

    originals = defaultdict(list)
    for item in previous:
        if isinstance(item, dict) and str(item.get("food_id", "")).startswith("local-"):
            originals[identity(item)].append(item)
    result = []
    for item in edited:
        matches = originals.get(identity(item))
        result.append(matches.pop(0) if matches else item)
    return result
