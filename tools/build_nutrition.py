"""Compile USDA public food composition files offline. No user data or network access."""

import csv
import gzip
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parents[1]
TMP = ROOT / "tmp/nutrition"
OUT = ROOT / "backend/app/data"
INPUTS = {
    "us.zip": "b80817294b8850530aaedf2e515c02593b1824f763a0ff356e5c2081643e6fd0",
    "survey.zip": "dfb06ae7ddc397ccd570b91c14b75438ab2ba39f64f22d321f61d4a52a77f3eb",
}
NUTRIENTS = {
    1008: "calories",
    1005: "carbs_g",
    1003: "protein_g",
    1079: "fiber_g",
    1004: "fat",
    2000: "sugar",
    1093: "sodium_mg",
}


def old_release(z):
    def rows(file):
        name = next(s for s in z.namelist() if s.endswith("/" + file + ".csv"))
        return csv.DictReader(io.TextIOWrapper(z.open(name), encoding="utf-8-sig"))

    items = {
        r["fdc_id"]: {"id": r["fdc_id"], "desc": r["description"], "db": "SR"}
        for r in rows("food")
    }
    for r in rows("food_nutrient"):
        k = NUTRIENTS.get(int(r["nutrient_id"]))
        if k and r["amount"] != "":
            items[r["fdc_id"]][k] = float(r["amount"])
    for r in rows("food_portion"):
        item = items[r["fdc_id"]]
        item.setdefault("measures", []).append(
            [r["modifier"], r["amount"], r["gram_weight"]]
        )
    return items.values()


def survey(z):
    with z.open("surveyDownload.json") as fp:
        assert fp.readline().strip().startswith(b'{"SurveyFoods":')
        for line in fp:
            if not line.startswith(b"{"):
                continue
            r, end = json.JSONDecoder().raw_decode(line.decode("utf8"))
            assert line.decode("utf8")[end:].strip() in (",", "", "]}", "]")
            item = {"id": str(r["fdcId"]), "desc": r["description"], "db": "FNDDS"}
            for n in r["foodNutrients"]:
                key = NUTRIENTS.get(n["nutrient"]["id"])
                if key and n.get("amount") is not None:
                    item[key] = n["amount"]
            item["measures"] = [
                [p["portionDescription"], 1, p["gramWeight"]] for p in r["foodPortions"]
            ]
            yield item


def measures_for(portions):
    units = {
        "cup": "杯",
        "cup (8 fl oz)": "杯",
        "tbsp": "汤匙",
        "tablespoon": "汤匙",
        "tsp": "茶匙",
        "teaspoon": "茶匙",
        "slice": "片",
        "fl oz": "毫升",
        "fl oz (no ice)": "毫升",
    }
    result = {}
    for label, amount, grams in portions:
        if not amount or float(amount) != 1 or not grams or float(grams) <= 0:
            continue
        unit = units.get(label.removeprefix("1 "))
        if not unit:
            continue
        grams = float(grams)
        if unit == "毫升":
            grams = round(grams / 29.5735, 3)
        result.setdefault(unit, set()).add(grams)
    return {k: next(iter(v)) for k, v in result.items() if len(v) == 1}


def main():
    OUT.mkdir(exist_ok=True, parents=True)
    output = io.StringIO(newline="")
    writer = csv.DictWriter(
        output,
        fieldnames=["id", "db", "desc", *NUTRIENTS.values()],
        lineterminator="\n",
    )
    writer.writeheader()
    weights = {}
    for name, parse in (("us.zip", old_release), ("survey.zip", survey)):
        raw = TMP / name
        if hashlib.sha256(raw.read_bytes()).hexdigest() != INPUTS[name]:
            raise ValueError("Unexpected file digest for " + name)
        count = complete = 0
        with (
            ZipFile(raw) as z,
            (TMP / (name + ".measures")).open("w", encoding="utf8") as measures,
        ):
            for row in parse(z):
                if "calories" not in row or row["calories"] < 0:
                    continue
                source = row.pop("measures", [])
                print(row["id"], source, file=measures)
                portion = measures_for(source)
                if portion:
                    weights[row["id"]] = portion
                assert all(row.get(key, 0) >= 0 for key in NUTRIENTS.values()), row
                writer.writerow(row)
                count += 1
                complete += all(key in row for key in NUTRIENTS.values())
        print(name, count, "rows with kcal,", complete, "complete")
    (OUT / "usda_measures.json").write_text(
        json.dumps(weights, ensure_ascii=False, sort_keys=True) + "\n",
        "utf8",
        newline="\n",
    )
    raw = output.getvalue().encode()
    with (
        (OUT / "usda.csv.gz").open("wb") as dst,
        gzip.GzipFile(filename="", mode="wb", fileobj=dst, mtime=0) as writer,
    ):
        writer.write(raw)
    print("USDA table content SHA-256", hashlib.sha256(raw).hexdigest())


if __name__ == "__main__":
    main()
