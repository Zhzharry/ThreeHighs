"""Offline reproducible smoke set. No private meals and no database connections."""

from collections import Counter
from pathlib import Path
from statistics import median
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.services.nutrition import FIELDS, catalogue, key, resolve  # noqa: E402

cases = {
    "米饭": "169757",
    "水煮蛋": "173424",
    "苹果": "171688",
    "纯牛奶": "171265",
    "香蕉": "173944",
    "生大米": "169756",
    "鸡胸肉": "171077",
    "燕麦片": "173904",
    "西兰花": "170379",
    "白馒头": "R2400201",
    "糙米饭": "169704",
    "水煮西兰花": "169967",
    "豆浆": "2705405",
    "鸡蛋面": "168926",
    "无花果": "173021",
    "干意面": "168927",
    "西红柿炒鸡蛋": "dish-tomatoegg",
    "鸡蛋羹": "dish-eggsteam",
    "小米粥": "dish-milletporridge",
    "可乐": "174852",
    "橙汁": "169098",
    "黑咖啡": "171890",
    "米饭饭": "169757",
    "平果": "171688",
    "鸡凶肉": "171077",
    "香焦": "173944",
    "西蓝华": "170379",
    "蛋炒饭饭": "dish-eggrice",
    "清炒西蓝花": "dish-plainbroccoli",
    "大碗米饭": "169757",
    "小份糙米饭": "169704",
    "煮熟的鸡蛋": "173424",
    "自己蒸的白米饭": "169757",
    "熟鸡胸": "171478",
    "蒸的馒头": "R2400201",
    "烫西兰花": "169967",
    "白米饭（熟长粒米，无盐）": "169757",
}

if __name__ == "__main__":
    start = time.perf_counter()
    db = catalogue()
    print("Cold load ms", round((time.perf_counter() - start) * 1000, 2))
    rows = list(db.items.values())
    print(
        "Items",
        len(rows),
        dict(Counter(db.priority.values())),
        "portions",
        sum(bool(r["portions"]) for r in rows),
    )
    print(
        "Complete", sum(all(v is not None for v in r["per100"].values()) for r in rows)
    )
    print("Missing", {k: sum(r["per100"][k] is None for r in rows) for k in FIELDS})
    strict = first = top = auto = wrong = 0
    durations = []
    for name, expected in cases.items():
        for _ in range(5):
            start = time.perf_counter()
            result = resolve({"name": name, "amount": "100g"}, [])
            durations.append((time.perf_counter() - start) * 1000)
        ids = [food["food_id"] for food in result["candidates"]]
        chosen = result["food"].get("food_id")
        strict += key(name) == key(db.items[expected]["name"])
        first += ids[:1] == [expected]
        top += expected in ids
        auto += bool(chosen)
        wrong += bool(chosen and chosen != expected)
        print(name, expected, chosen or "confirm", ids)
    print(
        "n, literal, top1, top6, auto, wrong-auto",
        len(cases),
        strict,
        first,
        top,
        auto,
        wrong,
    )
    print(
        "Local milliseconds (no HTTP or SQL) n, median, p95, max",
        len(durations),
        *[
            round(v, 3)
            for v in (
                median(durations),
                sorted(durations)[int(len(durations) * 0.95)],
                max(durations),
            )
        ],
    )

    # Freeze catalogue and algorithm first. Deterministic, broader perturbation set, no tuning.
    from random import Random

    aliases = sorted(
        (q, ids[0])
        for q, ids in db.aliases.items()
        if len(ids) == 1
        and 3 <= len(q) <= 8
        and all("\u4e00" <= c <= "\u9fff" for c in q)
    )
    sample = Random(2412).sample(aliases, min(400, len(aliases)))
    for tag, transform in [
        ("repeat", lambda q: q + q[-1]),
        ("omit", lambda q: q[:1] + q[2:]),
    ]:
        n = hit = first = wrong = conflicts = 0
        for q, fid in sample:
            query = transform(q)
            result = resolve({"name": query, "amount": "100g"}, [])
            ids = [c["food_id"] for c in result["candidates"]]
            n += 1
            hit += fid in ids
            first += ids[:1] == [fid]
            wrong += result["food"].get("food_id") not in (None, fid)
            conflicts += query in db.aliases and fid not in db.aliases[query]
        print(
            tag,
            "n, top1, top6, auto-other, real-name-collisions",
            n,
            first,
            hit,
            wrong,
            conflicts,
        )
