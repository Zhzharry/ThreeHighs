"""Food drafts require an explicit, separate diary save."""

import re
from datetime import timedelta
from pathlib import Path

from flask import request

from app.api.common.identity import current_user_id
from app.api.common.responses import fail, json_body, success
from app.api.fitness.resources import Personal, day, today
from app.extensions import db
from app.models import DailyRecord, MealRecord, MealTemplate
from app.repositories.daily_repository import DailyRepository
from app.services.nutrition import custom_entries, resolve, summarize, text_field
from app.services.report_files import FORMATS, _image, _recognize, read_bytes

PORTION = re.compile(
    r"(?:\d+(?:\.\d+)?|[零一二两三四五六七八九十百半]+)\s*(?:公斤|千克|克|kg|g|碗|个|片|杯|份|根|袋|毫升|ml|斤|两|勺)半?",
    re.I,
)


def parse_meal(text):
    text = text_field(text, "饮食描述", 500)
    meal = "extra"
    for kind, keys in (
        ("breakfast", "早餐|早饭|早上"),
        ("lunch", "午餐|中午|午饭"),
        ("dinner", "晚餐|晚上|晚饭"),
    ):
        if re.search(keys, text):
            meal = kind
    text = re.sub(
        r"^(?:请|帮我|我|记下|记录|记一下|今天|昨天|早上|早饭|晚饭|早餐|中午|午餐|午饭|晚餐|晚上|加餐|吃了?|喝了?|[:：\s])+",
        "",
        text,
    )
    foods = []
    for part in re.split(r"[,，、;；\n]|以及|还有|和", text):
        part = re.sub(r"^\s*(?:吃了?|喝了?)", "", part).strip(" 。")
        if not part:
            continue
        matches = list(PORTION.finditer(part))
        if (
            len(matches) > 1
            and part[: matches[0].start()].strip() == ""
            and part[matches[-1].end() :].strip()
        ):
            # A cup with a stated volume is a single portion.
            if (
                len(matches) == 2
                and not part[matches[0].end() : matches[1].start()].strip()
                and re.search("杯|袋", matches[0][0])
            ):
                part = part[matches[1].start() :]
                matches = list(PORTION.finditer(part))
            else:
                for i, m in enumerate(matches):
                    name = part[
                        m.end() : matches[i + 1].start()
                        if i + 1 < len(matches)
                        else None
                    ].strip()
                    if not name:
                        raise ValueError("请用逗号区分每种食物和份量")
                    foods.append(dict(name=name, amount=m[0]))
                continue
        if len(matches) > 1:
            raise ValueError("请用逗号区分每种食物和份量")
        name = PORTION.sub("", part).strip()
        if not name:
            raise ValueError("缺少食物名称")
        foods.append(dict(name=name, amount=matches[0][0] if matches else ""))
    if not 1 <= len(foods) <= 50:
        raise ValueError("请描述 1 至 50 项食物")
    custom = custom_entries()
    items = [resolve(x, custom)["food"] for x in foods]
    return dict(foods=items, meal_type=meal, summary=summarize(items))


class ParseResource(Personal):
    def post(self):
        return success(parse_meal(json_body().get("text")))


def parse_label(text):
    text = re.sub(r"[ \t]", "", text.lower())
    if re.search("每份|perserving", text):
        raise ValueError("多列标签请手动录入")
    bases = set(re.findall(r"(?:每|per)100(ml|毫升|g|克)", text))
    if len(bases) != 1:
        raise ValueError("请提供清晰的每100克或每100毫升单列标签")
    raw = dict(name="包装食品", manual_only=True, amount="100" + bases.pop())
    mapping = {
        "能量|热量|energy": "calories",
        "蛋白质|protein": "protein_g",
        "碳水化合物|carbohydrate": "carbs_g",
        "膳食纤维|fiber": "fiber_g",
        "脂肪|fat": "fat",
        "糖|sugars?": "sugar",
        "钠|sodium": "salt",
    }
    for label, key in mapping.items():
        matches = re.findall(
            r"^(?:"
            + label
            + r")[:：]?(\d{1,5}(?:\.\d{1,4})?)(千焦|千卡|大卡|kcal|kj|毫克|mg|克|g)(?:\d+(?:\.\d+)?%)?$",
            text,
            re.M,
        )
        if len(matches) != 1:
            continue
        value, unit = matches[0]
        x = float(value)
        if key == "calories" and unit in ("千焦", "千卡", "大卡", "kcal", "kj"):
            raw[key] = round(x / 4.184 if unit in ("kj", "千焦") else x, 2)
        elif key != "calories" and unit in ("mg", "毫克", "g", "克"):
            grams = x / 1000 if unit in ("mg", "毫克") else x
            if grams <= 100:
                raw[key] = round(grams * (2.5 if key == "salt" else 1), 4)
    if len(raw) == 3:
        raise ValueError("未提取到完整营养行，请手动填写")
    return raw


def label_portion(food, serving):
    """Rescale only the initial draft, retaining unknown nutrients and explicit zeros."""
    serving = (serving or "").strip()
    if not serving:
        return food
    if (
        not re.fullmatch(r"[0-9]{1,4}(?:[.][0-9]{1,2})?", serving)
        or not 0 < float(serving) <= 5000
    ):
        raise ValueError("食用量须大于 0 且不超过 5000，最多两位小数")
    draft = dict(food, amount=f"{float(serving):.8g}" + food["amount"][3:])
    for key in ("calories", "carbs_g", "protein_g", "fat", "fiber_g", "sugar", "salt"):
        if key in food:
            draft[key] = round(food[key] * float(serving) / 100, 4)
    return draft


class LabelResource(Personal):
    def post(self):
        f = request.files.get("file")
        suffix = Path(f.filename).suffix.lower() if f else ""
        if suffix not in FORMATS or suffix == ".pdf":
            return fail("请上传营养标签图片")
        with _image(read_bytes(f.stream), suffix) as image:
            image.thumbnail((2400, 2400))
            text, confidence = _recognize(image)
        source = parse_label(text)
        return success(
            dict(
                food=label_portion(source, request.form.get("serving")),
                per_100=source,
                confidence=confidence,
            )
        )


class TemplatesResource(Personal):
    def get(self):
        uid = current_user_id()
        end = day(request.args.get("date", today().isoformat()))
        recent = (
            db.session.query(MealRecord, DailyRecord.record_date)
            .join(DailyRecord, MealRecord.daily_record_id == DailyRecord.id)
            .filter(
                MealRecord.user_id == uid,
                DailyRecord.user_id == uid,
                DailyRecord.record_date <= end,
            )
            .order_by(DailyRecord.record_date.desc(), MealRecord.id.desc())
            .limit(30)
        )
        rows = (
            MealTemplate.query.filter_by(user_id=uid)
            .order_by(MealTemplate.id.desc())
            .limit(100)
        )
        return success(
            dict(
                templates=[dict(id=r.id, name=r.name, foods=r.foods) for r in rows],
                recent=[
                    dict(
                        DailyRepository.serialize_meal(r),
                        date=d.isoformat(),
                        yesterday=d == end - timedelta(days=1),
                    )
                    for r, d in recent
                ],
            )
        )

    def post(self):
        uid = current_user_id()
        data = json_body()
        name = text_field(data.get("name"), "名称", 60)
        row = (
            MealRecord.query.filter_by(user_id=uid, id=data["meal_id"]).first()
            if type(data.get("meal_id")) is int and 0 < data["meal_id"] < 2**63
            else None
        )
        foods = DailyRepository._foods(row) if row else data.get("foods")
        if not name or not isinstance(foods, list) or not 1 <= len(foods) <= 50:
            return fail("请提供名称和食物")
        if MealTemplate.query.filter_by(user_id=uid).count() >= 100:
            return fail("已收藏 100 项，请先清理")
        if not row:
            entries = custom_entries()
            foods = [resolve(x, entries)["food"] for x in foods]
        saved = MealTemplate(user_id=uid, name=name, foods=foods)
        db.session.add(saved)
        db.session.commit()
        return success(dict(id=saved.id))

    def delete(self):
        key = request.args.get("id", "")
        if not re.fullmatch(r"[1-9]\d{0,17}", key):
            return fail("编号无效")
        if not MealTemplate.query.filter_by(
            user_id=current_user_id(), id=int(key)
        ).delete():
            return fail("收藏不存在", 40401, 404)
        db.session.commit()
        return success(True)
