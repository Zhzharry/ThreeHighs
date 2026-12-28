"""Workout logs and effective-dated plans, mounted by register(api)."""

import re
from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal

from flask import current_app, g, request
from flask_restful import Resource
from sqlalchemy import func
from sqlalchemy.exc import IntegrityError

from app.api.common.identity import current_user_id
from app.api.common.responses import fail, success
from app.extensions import db
from app.models.training import Workout, WorkoutPlan
from app.repositories import DailyRepository
from app.services import demo_store

# 2024 Adult Compendium activity codes and pace assumptions are in docs/training.md.
MET = {
    "general": 3.5,
    "vigorous": 6.0,
    "circuit": 5.0,
    "walk": 3.8,
    "run": 8.5,
    "cycle": 6.8,
    "swim": 5.8,
}
CARDIO = {"walk", "run", "cycle", "swim"}
FACTORS = {
    "per_side": 2,
    "total": 1,
    "single": 1,
    "bodyweight": 1,
    "assisted": 0,
    "timed": 0,
}
SUM_FIELDS = ("volume_kg", "sets_count", "duration_min", "active_kcal", "gross_kcal")


class InvalidInput(ValueError):
    pass


def _day(value):
    try:
        day = date.fromisoformat(value)
    except (TypeError, ValueError):
        raise InvalidInput("日期格式必须为 YYYY-MM-DD") from None
    if day.year < 1900 or day.isoformat() != value:
        raise InvalidInput("日期必须为 YYYY-MM-DD，年份至少为 1900")
    return day


def _text(value, key, limit, required=False):
    if not isinstance(value, str) or re.search(r"[\ud800-\udfff]", value):
        raise InvalidInput(f"{key} 必须是有效文本")
    value = value.strip()
    if len(value) > limit or (required and not value):
        raise InvalidInput(f"{key} 长度应为 {int(required)} 至 {limit} 个字符")
    return value


def _number(obj, key, low, high, places=0):
    value = obj.get(key)
    if type(value) not in (int, float) or not low <= value <= high:
        raise InvalidInput(f"{key} 必须为 {low} 至 {high} 的数字")
    number = Decimal(str(value))
    if number != round(number, places):
        raise InvalidInput(
            f"{key} 最多保留 {places} 位小数" if places else f"{key} 必须为整数"
        )
    return float(number) if places else int(number)


def _list(obj, key, low, high):
    items = obj.get(key)
    if not isinstance(items, list) or not low <= len(items) <= high:
        raise InvalidInput(f"{key} 应为含 {low} 至 {high} 项的数组")
    if not all(isinstance(item, dict) for item in items):
        raise InvalidInput(f"{key} 中每一项都必须是对象")
    return items


def _training_set(raw, timed):
    if any(raw.get(key, True) is not True for key in ("completed", "done", "is_done")):
        raise InvalidInput("请仅提交已完成的组")
    result = {
        "weight_kg": _number(raw, "weight_kg", 0, 2000, 2),
        "reps": _number(raw, "reps", 0 if timed else 1, 10000),
    }
    if timed or raw.get("seconds") is not None:
        result["seconds"] = _number(raw, "seconds", 1 if timed else 0, 86400)
    if raw.get("rest_seconds") is not None:
        result["rest_seconds"] = _number(raw, "rest_seconds", 0, 86400)
    if raw.get("rpe") is not None:
        result["rpe"] = _number(raw, "rpe", 1, 10, 1)
    if "note" in raw:
        result["note"] = _text(raw["note"], "组备注", 200)
    return result


def _exercises(body, *, allow_empty):
    result = []
    count = 0
    for raw in _list(body, "exercises", 0 if allow_empty else 1, 50):
        mode = raw.get("mode")
        if not isinstance(mode, str) or mode not in FACTORS:
            raise InvalidInput("动作 mode 无效")
        sets = _list(raw, "sets", 1, 100)
        count += len(sets)
        if count > 200:
            raise InvalidInput("每场训练或单日计划最多 200 组")
        exercise = {
            "name": _text(raw.get("name"), "动作名", 100, required=True),
            "mode": mode,
            "sets": [_training_set(item, mode == "timed") for item in sets],
        }
        if "equipment" in raw:
            exercise["equipment"] = _text(raw["equipment"], "器械", 100)
        result.append(exercise)
    return result


def _totals(exercises):
    volume = Decimal(0)
    count = 0
    for exercise in exercises:
        factor = FACTORS[exercise["mode"]]
        count += len(exercise["sets"])
        for item in exercise["sets"]:
            volume += Decimal(str(item["weight_kg"])) * item["reps"] * factor
    return volume, count


def _workout_fields(body):
    day = _day(body.get("date"))
    if day.isoformat() > demo_store.today_str():
        raise InvalidInput("不能记录未来训练")
    intensity = body.get("intensity")
    if not isinstance(intensity, str) or intensity not in MET:
        raise InvalidInput("训练 intensity 无效")
    weight = Decimal(str(_number(body, "weight_kg", 20, 300, 2)))
    minutes = _number(body, "duration_min", 1, 1440)
    exercises = _exercises(body, allow_empty=intensity in CARDIO)
    volume, count = _totals(exercises)
    met = Decimal(str(MET[intensity]))

    grade = heart = None
    if body.get("heart_rate") is not None:
        heart = _number(body, "heart_rate", 1, 300)
    if body.get("grade_pct") is not None:
        grade = _number(body, "grade_pct", 0, 25, 2)
        speed = _number(body, "distance_km", 0, 5000, 3) * 1000 / minutes
        if intensity == "walk" and 50 <= speed <= 100:
            oxygen = 3.5 + speed * (0.1 + 1.8 * grade / 100)
        elif intensity == "run" and 134 < speed <= 400:
            oxygen = 3.5 + speed * (0.2 + 0.9 * grade / 100)
        else:
            raise InvalidInput(
                "坡度估算只适用于步行 3–6 km/h 或跑步大于 8.04 且不超过 24 km/h，其他情况请留空"
            )
        met = Decimal(str(oxygen / 3.5)).quantize(Decimal("0.1"), ROUND_HALF_UP)

    def kcal(factor):
        return (factor * weight * minutes / 60).quantize(Decimal("0.01"), ROUND_HALF_UP)

    return {
        "grade_pct": grade,
        "heart_rate": heart,
        "record_date": day,
        "name": _text(body.get("name"), "训练名", 100, required=True),
        "weight_kg": weight,
        "duration_min": minutes,
        "intensity": intensity,
        "distance_km": _number(body, "distance_km", 0, 5000, 3)
        if body.get("distance_km") is not None
        else None,
        "note": _text(body.get("note", ""), "训练备注", 500),
        "exercises": exercises,
        "volume_kg": volume,
        "sets_count": count,
        "met": met,
        "gross_kcal": kcal(met),
        "active_kcal": kcal(met - 1),
    }


def _plan_items(body, today):
    for key in ("date", "effective_date"):
        if key in body and _day(body[key]) != today:
            raise InvalidInput("计划只能从今天生效")
    by_day = {}
    for raw in _list(body, "items", 0, 7):
        weekday = _number(raw, "weekday", 1, 7)
        if weekday in by_day:
            raise InvalidInput("同一星期几只能提交一次")
        by_day[weekday] = {
            "weekday": weekday,
            "name": _text(raw.get("name"), "计划名", 100, required=True),
            "exercises": _exercises(raw, allow_empty=True),
        }
    return [by_day[key] for key in sorted(by_day)]


def _serialize(row):
    return {
        "id": row.id,
        **(
            {
                "grade_pct": float(row.grade_pct),
                "speed_kmh": round(float(row.distance_km) * 60 / row.duration_min, 2),
            }
            if row.grade_pct is not None
            else {}
        ),
        **({"heart_rate": row.heart_rate} if row.heart_rate is not None else {}),
        "date": row.record_date.isoformat(),
        "name": row.name,
        "weight_kg": float(row.weight_kg),
        "duration_min": row.duration_min,
        "intensity": row.intensity,
        "distance_km": float(row.distance_km) if row.distance_km is not None else None,
        "note": row.note,
        "exercises": row.exercises,
        "volume_kg": float(row.volume_kg),
        "sets_count": row.sets_count,
        "met": float(row.met),
        "gross_kcal": float(row.gross_kcal),
        "active_kcal": float(row.active_kcal),
    }


def _page_arg(key, default, maximum):
    value = request.args.get(key, str(default))
    if not re.fullmatch(r"[0-9]{1,8}", value) or not 1 <= int(value) <= maximum:
        raise InvalidInput(f"{key} 必须是 1 至 {maximum} 的整数")
    return int(value)


def _summary(totals, count):
    return {
        "count": count,
        "volume_kg": float(totals["volume_kg"]),
        "sets_count": int(totals["sets_count"]),
        "duration_min": int(totals["duration_min"]),
        "active_kcal": float(totals["active_kcal"]),
        "gross_kcal": float(totals["gross_kcal"]),
    }


def _filtered(query, name, offset, limit):
    # Keep at most one page of details. Match in Python to avoid DB-dependent
    # JSON operators and case-insensitive MySQL collations.
    items = []
    daily = {}
    totals = dict.fromkeys(SUM_FIELDS, 0)
    count = 0
    for row in query.yield_per(32):
        matched = [ex for ex in row.exercises if ex["name"] == name]
        if not matched:
            continue
        volume, sets = _totals(matched)
        totals["volume_kg"] += volume
        totals["sets_count"] += sets
        # Time and energy belong to the session even when a name occurs twice.
        totals["duration_min"] += row.duration_min
        totals["active_kcal"] += row.active_kcal
        totals["gross_kcal"] += row.gross_kcal
        day = row.record_date.isoformat()
        point = daily.setdefault(
            day, {"date": day, "volume_kg": 0, "sets_count": 0, "count": 0}
        )
        point["volume_kg"] += volume
        point["sets_count"] += sets
        point["count"] += 1
        if offset <= count < offset + limit:
            items.append(
                dict(
                    _serialize(row),
                    exercises=matched,
                    volume_kg=float(volume),
                    sets_count=sets,
                )
            )
        count += 1
    digest = list(reversed(daily.values()))
    for point in digest:
        point["volume_kg"] = float(point["volume_kg"])
    return {
        "items": items,
        "total": count,
        "summary": _summary(totals, count),
        "digest": digest,
    }


def _history(user_id):
    end = _day(request.args.get("end_date", demo_store.today_str()))
    start = (
        _day(request.args["start_date"])
        if "start_date" in request.args
        else max(date(1900, 1, 1), end - timedelta(days=29))
    )
    if not 0 <= (end - start).days < 366:
        raise InvalidInput("日期区间应为 1 至 366 天（含首尾）")
    limit = _page_arg("page_size", 50, 100)
    offset = (_page_arg("page", 1, 10000000) - 1) * limit
    query = Workout.query.filter_by(user_id=user_id).filter(
        Workout.record_date.between(start, end)
    )
    ordered = query.order_by(Workout.record_date.desc(), Workout.id.desc())
    if "exercise" in request.args:
        name = _text(request.args["exercise"], "动作名", 100, required=True)
        return _filtered(ordered, name, offset, limit)

    sums = [func.sum(getattr(Workout, key)) for key in SUM_FIELDS]
    count, *values = query.with_entities(func.count(Workout.id), *sums).one()
    totals = {key: value or 0 for key, value in zip(SUM_FIELDS, values)}
    items = [_serialize(row) for row in ordered.offset(offset).limit(limit)]
    return {"items": items, "total": count, "summary": _summary(totals, count)}


class _TrainingResource(Resource):
    def dispatch_request(self, *args, **kwargs):
        identity = getattr(g, "identity", None)
        if not identity and current_app.config.get("AUTH_REQUIRED", True):
            return fail("请先登录", 40101, 401)
        if identity and (identity.get("role") != "user" or not identity.get("user_id")):
            return fail("需要用户身份", 40301, 403)
        self.user_id = current_user_id()
        if request.method in {"POST", "PUT"}:
            self.body = request.get_json(silent=True)
            if not isinstance(self.body, dict):
                return fail("请求体必须是 JSON 对象")
        try:
            return super().dispatch_request(*args, **kwargs)
        except InvalidInput as exc:
            db.session.rollback()
            return fail(str(exc))
        except IntegrityError:
            db.session.rollback()
            return fail("记录发生冲突，请刷新后重试", 40901, 409)


def _save_workout(row):
    db.session.add(row)
    db.session.flush()
    # Capture this write's result before commit expires the ORM object.
    data = _serialize(row)
    db.session.commit()
    return success(data)


class WorkoutsResource(_TrainingResource):
    def get(self):
        return success(_history(self.user_id))

    def post(self):
        return _save_workout(
            Workout(user_id=self.user_id, **_workout_fields(self.body))
        ), 201


class WorkoutResource(_TrainingResource):
    def _locked_row(self, workout_id):
        DailyRepository.lock_user(self.user_id)
        return (
            Workout.query.filter_by(id=workout_id, user_id=self.user_id)
            .populate_existing()
            .with_for_update()
            .one_or_none()
        )

    def put(self, workout_id):
        fields = _workout_fields(self.body)
        row = self._locked_row(workout_id)
        if row is None:
            db.session.rollback()
            return fail("训练记录不存在", 40401, 404)
        for key, value in fields.items():
            setattr(row, key, value)
        return _save_workout(row)

    def delete(self, workout_id):
        row = self._locked_row(workout_id)
        if row is None:
            db.session.rollback()
            return fail("训练记录不存在", 40401, 404)
        db.session.delete(row)
        db.session.commit()
        return success({"id": workout_id})


class WorkoutPlansResource(_TrainingResource):
    def get(self):
        day = _day(request.args.get("date", demo_store.today_str()))
        row = (
            WorkoutPlan.query.filter_by(user_id=self.user_id)
            .filter(WorkoutPlan.effective_date <= day)
            .order_by(WorkoutPlan.effective_date.desc())
            .first()
        )
        return success({"items": row.items if row else []})

    def put(self):
        today = _day(demo_store.today_str())
        items = _plan_items(self.body, today)
        DailyRepository.lock_user(self.user_id)
        row = (
            WorkoutPlan.query.filter_by(user_id=self.user_id, effective_date=today)
            .populate_existing()
            .with_for_update()
            .one_or_none()
        )
        if row is None:
            row = WorkoutPlan(user_id=self.user_id, effective_date=today)
            db.session.add(row)
        row.items = items
        db.session.commit()
        return success({"items": items})


def register(api):
    api.add_resource(WorkoutsResource, "/fitness/workouts")
    api.add_resource(WorkoutResource, "/fitness/workouts/<int:workout_id>")
    api.add_resource(WorkoutPlansResource, "/fitness/plans")
