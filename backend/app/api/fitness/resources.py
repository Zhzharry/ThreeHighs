"""Personal measurements and energy ledger. All dates refer to Beijing calendar days."""

from datetime import date, timedelta
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation
from hashlib import sha256

from flask import current_app, request
from flask_restful import Resource

from app.api.common.identity import current_user_id
from app.api.common.responses import fail, json_body, success
from app.extensions import db
from app.models import DailyRecord, HealthProfile, MealRecord, VitalRecord
from app.models.fitness import BodyMeasurement, EnergyLog, WeightGoal
from app.repositories.daily_repository import DailyRepository
from app.services import demo_store


def today():
    return date.fromisoformat(demo_store.today_str())


def day(value, future=False):
    try:
        result = date.fromisoformat(value)
        if (
            result.isoformat() == value
            and result.year >= 1900
            and (future or result <= today())
        ):
            return result
    except (ValueError, TypeError, OverflowError):
        pass
    raise ValueError("请使用有效的日期，记录不能晚于今天")


def number(data, field, low, high, optional=False):
    value = data.get(field)
    if optional and value in (None, ""):
        return None
    try:
        numeric = Decimal(str(value))
        if numeric.is_finite() and low <= numeric <= high:
            return numeric.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    except (InvalidOperation, OverflowError):
        pass
    raise ValueError(f"{field} 请填写 {low} 至 {high} 之间的数字")


def num(value):
    return float(value) if value is not None else None


def owned(model, uid, d):
    return (
        model.query.filter_by(user_id=uid, record_date=d)
        .with_for_update()
        .one_or_none()
    )


def write(model, uid, d, **fields):
    row = owned(model, uid, d)
    if row is None:
        row = model(user_id=uid, record_date=d)
        db.session.add(row)
    for key, value in fields.items():
        setattr(row, key, value)
    db.session.commit()
    return success({"date": d.isoformat()})


class Personal(Resource):
    def dispatch_request(self, *args, **kwargs):
        try:
            return super().dispatch_request(*args, **kwargs)
        except ValueError as exc:
            db.session.rollback()
            return fail(str(exc))


class MeasurementResource(Personal):
    def put(self):
        data = json_body()
        uid, d = current_user_id(), day(data.get("date"))
        weight = number(data, "weight_kg", 20, 300)
        height = number(data, "height_cm", 80, 240, True)
        waist = number(data, "waist_cm", 20, 300, True)
        fat = number(data, "body_fat_pct", 1, 90, True)
        DailyRepository.lock_user(uid)
        existing = owned(BodyMeasurement, uid, d)
        if height is None:
            if existing:
                height = existing.height_cm
            else:
                profile = HealthProfile.query.filter_by(user_id=uid).first()
                height = profile.height_cm if profile else None
        if existing:
            if "waist_cm" not in data:
                waist = existing.waist_cm
            if "body_fat_pct" not in data:
                fat = existing.body_fat_pct
        return write(
            BodyMeasurement,
            uid,
            d,
            weight_kg=weight,
            height_cm=height,
            waist_cm=waist,
            body_fat_pct=fat,
        )


class MeasurementDayResource(Personal):
    def delete(self, record_date):
        uid, d = current_user_id(), day(record_date)
        DailyRepository.lock_user(uid)
        row = owned(BodyMeasurement, uid, d)
        if not row:
            return fail("没有该日的健身体测", 40401, 404)
        db.session.delete(row)
        db.session.commit()
        return success(True)


class GoalResource(Personal):
    def put(self):
        data = json_body()
        uid = current_user_id()
        start = number(data, "start_kg", 20, 300)
        target = number(data, "target_kg", 20, 300)
        end = day(data.get("target_date"), future=True)
        DailyRepository.lock_user(uid)
        d = today()
        if end <= d or start == target:
            return fail("目标日期需晚于今天，目标体重需与起始体重不同")
        return write(
            WeightGoal, uid, d, start_kg=start, target_kg=target, target_date=end
        )

    def delete(self):
        uid = current_user_id()
        DailyRepository.lock_user(uid)
        return write(
            WeightGoal, uid, today(), start_kg=None, target_kg=None, target_date=None
        )


def meal_rows(uid, d, lock=False):
    q = MealRecord.query.join(
        DailyRecord, DailyRecord.id == MealRecord.daily_record_id
    ).filter(
        DailyRecord.record_date == d,
        DailyRecord.user_id == uid,
        MealRecord.user_id == uid,
    )
    return (q.with_for_update() if lock else q).all()


def meal_revision(rows):
    # Detect even equal-calorie substitutions while a confirmation form is open.
    version = sha256()
    for row in sorted(rows, key=lambda r: r.id):
        version.update(
            f"{row.id}:{row.meal_type}:{row.meal_name!r}:{row.food_text!r}\n".encode()
        )
    return version.hexdigest()


def nutrition(rows):
    items = []
    for row in rows:
        foods = DailyRepository._foods(row)
        items.extend(foods or [{}])
    result = {}
    for key in ("calories", "protein_g", "carbs_g", "fiber_g", "sugar", "salt", "fat"):
        values = []
        for item in items:
            if not isinstance(item, dict) or item.get(key) is None:
                continue
            try:
                value = Decimal(str(item[key]))
                if value.is_finite() and 0 <= value <= Decimal("999999.99"):
                    values.append(value)
            except InvalidOperation:
                continue
        result[key] = (
            round(float(sum(values)), 2)
            if values and len(values) == len(items)
            else None
        )
    result["intake_kcal"] = result.pop("calories")
    result["missing_meal_calories"] = result["intake_kcal"] is None
    result["meal_count"] = len(rows)
    return result


class EnergyResource(Personal):
    def put(self):
        data = json_body()
        d, uid = day(data.get("date")), current_user_id()
        base = number(data, "baseline_kcal", 1, 30000, True)
        complete = data.get("complete")
        if not isinstance(complete, bool):
            return fail("请确认是否已记录全天饮食")
        DailyRepository.lock_user(uid)
        rows = meal_rows(uid, d, True)
        if (
            complete
            and "meal_revision" in data
            and data["meal_revision"] != meal_revision(rows)
        ):
            return fail("饮食已更新，请刷新并重新确认全天饮食", 40901, 409)
        if complete and nutrition(rows)["missing_meal_calories"]:
            return fail("请先记录当天饮食，补齐每项热量后再确认")
        return write(EnergyLog, uid, d, complete=complete, baseline_kcal=base)


def measurements(uid, start, end, profile):
    """Merge daily weights and dedicated snapshots, preferring the latter on collisions."""
    window = start - timedelta(days=6)
    by_date = {}
    rows = (
        db.session.query(
            DailyRecord.record_date, VitalRecord.weight_kg, VitalRecord.demo_fields
        )
        .join(VitalRecord, DailyRecord.id == VitalRecord.daily_record_id)
        .filter(
            DailyRecord.user_id == uid,
            VitalRecord.user_id == uid,
            DailyRecord.record_date.between(window, end),
            VitalRecord.weight_kg.isnot(None),
        )
    )
    for d, w, marks in rows:
        if "weight_kg" not in (marks or []):
            by_date[d] = dict(
                weight_kg=num(w),
                height_cm=None,
                waist_cm=None,
                body_fat_pct=None,
                source="daily",
            )
    for item in BodyMeasurement.query.filter(
        BodyMeasurement.user_id == uid, BodyMeasurement.record_date.between(window, end)
    ):
        by_date[item.record_date] = dict(
            weight_kg=num(item.weight_kg),
            height_cm=num(item.height_cm),
            waist_cm=num(item.waist_cm),
            body_fat_pct=num(item.body_fat_pct),
            source="fitness",
        )
    result = []
    for d in sorted(by_date):
        if d < start:
            continue
        row = by_date[d]
        height = row["height_cm"]
        weights = [
            by_date[x]["weight_kg"]
            for i in range(7)
            if (x := d - timedelta(days=i)) in by_date
        ]
        result.append(
            dict(
                row,
                date=d.isoformat(),
                avg7_kg=round(sum(weights) / len(weights), 2),
                avg7_days=len(weights),
                bmi=round(row["weight_kg"] / (height / 100) ** 2, 1)
                if height
                else None,
            )
        )
    latest = max(by_date, default=None)
    if latest is None:
        body = (
            BodyMeasurement.query.filter(
                BodyMeasurement.user_id == uid, BodyMeasurement.record_date < window
            )
            .order_by(BodyMeasurement.record_date.desc())
            .first()
        )
        previous = (
            db.session.query(
                DailyRecord.record_date, VitalRecord.weight_kg, VitalRecord.demo_fields
            )
            .join(VitalRecord, DailyRecord.id == VitalRecord.daily_record_id)
            .filter(
                DailyRecord.user_id == uid,
                VitalRecord.user_id == uid,
                DailyRecord.record_date < window,
                VitalRecord.weight_kg.isnot(None),
            )
            .order_by(DailyRecord.record_date.desc())
        )
        # A more recent demonstration must not obscure a prior real measurement.
        if body:
            previous = previous.filter(DailyRecord.record_date > body.record_date)
        older = next(
            (
                r
                for r in previous.yield_per(32)
                if "weight_kg" not in (r.demo_fields or [])
            ),
            None,
        )
        if body:
            by_date[body.record_date] = dict(
                weight_kg=num(body.weight_kg), height_cm=num(body.height_cm)
            )
        if older:
            by_date.setdefault(
                older.record_date, dict(weight_kg=num(older.weight_kg), height_cm=None)
            )
        latest = max(by_date, default=None)
    selected = by_date.get(latest, {})
    weight = selected.get("weight_kg")
    height = selected.get("height_cm")
    if profile and end == today():
        weight = weight or num(profile.weight_kg)
        height = height or num(profile.height_cm)
    return result, weight, height, latest


def goal_status(uid, end, weight, last):
    g = (
        WeightGoal.query.filter(
            WeightGoal.user_id == uid, WeightGoal.record_date <= end
        )
        .order_by(WeightGoal.record_date.desc())
        .first()
    )
    if g is None or g.target_kg is None:
        return None
    start, target = num(g.start_kg), num(g.target_kg)
    progress = (
        (weight - start) / (target - start) * 100
        if weight and last and last >= g.record_date
        else 0
    )
    return dict(
        start_date=g.record_date.isoformat(),
        start_kg=start,
        target_kg=target,
        target_date=g.target_date.isoformat(),
        progress_pct=round(max(0, min(100, progress)), 1),
    )


class FitnessOverviewResource(Personal):
    def get(self):
        from app.models.training import Workout

        uid = current_user_id()
        end = day(request.args.get("date", demo_store.today_str()))
        days = request.args.get("days", 30, type=int)
        if (
            not days
            or not 1 <= days <= 366
            or ("days" in request.args and request.args.get("days") != str(days))
        ):
            return fail("days 必须为 1 至 366 的整数")
        start = end - timedelta(days=days - 1)
        profile = HealthProfile.query.filter_by(user_id=uid).first()
        history, weight, height, last = measurements(uid, start, end, profile)
        totals = dict(
            db.session.query(Workout.record_date, db.func.sum(Workout.active_kcal))
            .filter(Workout.user_id == uid, Workout.record_date.between(start, end))
            .group_by(Workout.record_date)
            .all()
        )
        rows = meal_rows(uid, end)
        food = nutrition(rows)
        food["meal_revision"] = meal_revision(rows)
        food["demo_environment"] = bool(current_app.config.get("SEED_DEMO"))
        energy = EnergyLog.query.filter_by(user_id=uid, record_date=end).first()
        base = num(energy.baseline_kcal) if energy else None
        active = round(num(totals.get(end, 0)), 2)
        complete = bool(
            energy and energy.complete and not food["missing_meal_calories"]
        )
        deficit = (
            round(base + active - food["intake_kcal"], 2) if base and complete else None
        )
        return success(
            dict(
                date=end.isoformat(),
                weight_kg=weight,
                height_cm=height,
                weight_date=last.isoformat() if last else None,
                measurements=history,
                training_dates=sorted(x.isoformat() for x in totals),
                goal=goal_status(uid, end, weight, last),
                energy=dict(
                    food,
                    active_kcal=active,
                    baseline_kcal=base,
                    complete=complete,
                    deficit_kcal=deficit,
                ),
            )
        )


def register(api):
    api.add_resource(FitnessOverviewResource, "/fitness/overview")
    api.add_resource(MeasurementResource, "/fitness/measurements")
    api.add_resource(
        MeasurementDayResource, "/fitness/measurements/<string:record_date>"
    )
    api.add_resource(GoalResource, "/fitness/goal")
    api.add_resource(EnergyResource, "/fitness/energy")
