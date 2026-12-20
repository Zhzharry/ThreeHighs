"""Convert the pinned TFND March 2024 open data snapshot. See backend/app/data/NOTICE.md."""

from pathlib import Path
import csv
import hashlib
import sys

root = Path(__file__).resolve().parents[1]
tmp = root / "tmp/nutrition"
sys.path.insert(0, str(tmp / "lib"))
from opencc import OpenCC  # noqa: E402

cc = OpenCC("t2s")
src = tmp / "tw.csv"
assert (
    hashlib.sha256(src.read_bytes()).hexdigest()
    == "4670ababc656e1136a8f10faff7e0a59c7700ff988e95ec471870132ea7c6d64"
)
fields = ["熱量", "總碳水化合物", "粗蛋白", "膳食纖維", "粗脂肪", "糖質總量", "鈉"]
with (
    src.open(encoding="utf-8-sig") as fp,
    (root / "backend/app/data/tfnd.csv").open("w", newline="", encoding="utf8") as out,
):
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(
        [
            "id",
            "name",
            "original",
            "calories",
            "carbs_g",
            "protein_g",
            "fiber_g",
            "fat",
            "sugar",
            "sodium_mg",
        ]
    )
    seen = set()
    comparable = near100 = 0
    for row in csv.DictReader(fp):
        if row["PER_PORTION_WEIGHT"] not in ("NA", "0", "100"):
            mass = [row[k] for k in ("水分", "總碳水化合物", "粗蛋白", "粗脂肪", "灰分")]
            if "NA" not in mass:
                comparable += 1
                near100 += abs(sum(map(float, mass)) - 100) <= 1
        if row["ITEM"] == "泡芙(巧克力)":
            assert row["PER_PORTION_WEIGHT"] == "3" and row["熱量"] == "590"
        # Omit questionable values instead of clipping them to 100.
        items = [
            row[k]
            if row[k] != "NA"
            and 0
            <= float(row[k])
            <= (1000 if k == "熱量" else 40000 if k == "鈉" else 100)
            else ""
            for k in fields
        ]
        assert row["ID"] not in seen and items[0]
        seen.add(row["ID"])
        writer.writerow([row["ID"], cc.convert(row["ITEM"]), row["ITEM"], *items])
    print(len(seen), "TFND items", near100, "of", comparable, "mass sums within 1g of 100g")
    assert (len(seen), near100, comparable) == (2161, 1035, 1096)
