from __future__ import annotations

import calendar
import json
from datetime import date, datetime
from decimal import Decimal

from app.extensions import db
from app.models import DailyRecord, HealthAlert, MealRecord, User, VitalRecord


MEAL_NAMES = {"breakfast": "早餐", "lunch": "午餐", "dinner": "晚餐", "extra": "加餐"}


def _now():
    from app.services.demo_store import CN_TZ

    return datetime.now(CN_TZ).replace(tzinfo=None, microsecond=0)


def _datetime(value, fallback=None):
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if value:
        try:
            return datetime.fromisoformat(str(value)).replace(tzinfo=None)
        except ValueError:
            pass
    return fallback or _now()


def _date(value):
    if isinstance(value, date):
        return value
    return datetime.strptime(str(value), "%Y-%m-%d").date()


def _number(value):
    return float(value) if isinstance(value, Decimal) else value


class DailyRepository:
    @staticmethod
    def serialize_record(row):
        return {
            "id": row.id,
            "record_date": row.record_date.isoformat(),
            "completion_rate": row.completion_rate or 0,
            "health_score": row.health_score,
            "summary": row.summary,
            "note": row.note or "",
            "mood": row.mood or "",
            "status": "editing",
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    @classmethod
    def get_by_date(cls, record_date, user_id=1):
        return DailyRecord.query.filter_by(
            user_id=user_id, record_date=_date(record_date)
        ).one_or_none()

    @staticmethod
    def get_by_id(record_id, user_id=1):
        return DailyRecord.query.filter_by(id=record_id, user_id=user_id).one_or_none()

    @staticmethod
    def lock_user(user_id):
        # Serialize first inserts too, when there is no daily row to lock yet.
        connection = db.session.connection()
        if connection.dialect.name == "sqlite":
            if not connection.connection.driver_connection.in_transaction:
                connection.exec_driver_sql("BEGIN IMMEDIATE")
        else:
            db.session.query(User.id).filter_by(id=user_id).with_for_update().one()

    @classmethod
    def get_or_create(cls, record_date, user_id=1, create=True, *, exclusive=False):
        if not create:
            return cls.get_by_date(record_date, user_id)
        cls.lock_user(user_id)
        row = (
            DailyRecord.query.filter_by(user_id=user_id, record_date=_date(record_date))
            .populate_existing()
            .with_for_update()
            .one_or_none()
        )
        if row is not None and exclusive:
            return None
        if row is None:
            now = _now()
            row = DailyRecord(
                user_id=user_id,
                record_date=_date(record_date),
                completion_rate=0,
                health_score=None,
                summary="",
                note="",
                mood="",
                created_at=now,
                updated_at=now,
            )
            db.session.add(row)
            db.session.flush()
        return row

    @classmethod
    def update(cls, record_id, payload, user_id=1):
        row = cls.get_by_id(record_id, user_id)
        if row is None:
            return None
        for key in ("note", "mood", "summary"):
            if key in payload:
                setattr(row, key, payload[key])
        row.updated_at = _now()
        db.session.commit()
        return cls.serialize_record(row)

    @classmethod
    def set_completion(cls, record_id, completion_rate, user_id=1):
        row = cls.get_by_id(record_id, user_id)
        if row is None:
            return False
        row.completion_rate = completion_rate
        row.updated_at = _now()
        db.session.commit()
        return True

    @classmethod
    def calendar_marks(cls, month, user_id=1):
        month_start = datetime.strptime(month, "%Y-%m").date()
        _, last_day = calendar.monthrange(month_start.year, month_start.month)
        start = date(month_start.year, month_start.month, 1)
        end = date(month_start.year, month_start.month, last_day)
        from app.models import BodyMeasurement, HealthReading, Workout, MedicalReport, BodyDetail

        # One query even for a full month. A workout-only day must not create a diary.
        sources = (DailyRecord.record_date, BodyMeasurement.record_date,
                   HealthReading.reading_date, Workout.record_date, BodyDetail.record_date, MedicalReport.report_date, HealthAlert.record_date)
        dates = db.union(*(
            db.select(col.label("day")).where(
                col.class_.user_id == user_id, col.between(start, end)
            ) for col in sources
        )).subquery()
        has_alert = db.session.query(HealthAlert.id).filter(
            HealthAlert.user_id == user_id, HealthAlert.record_date == dates.c.day
        ).exists()
        rows = (
            db.session.query(dates.c.day, DailyRecord.completion_rate, has_alert)
            .select_from(dates)
            .outerjoin(DailyRecord, db.and_(
                DailyRecord.user_id == user_id, DailyRecord.record_date == dates.c.day
            ))
            .order_by(dates.c.day)
            .all()
        )
        days = [
            {
                "date": day.isoformat(),
                "has_record": True,
                "completion_rate": rate or 0,
                "has_alert": bool(alert),
            }
            for day, rate, alert in rows
        ]
        return {"month": month, "days": days}

    @staticmethod
    def serialize_vital(row):
        if row is None:
            return {}
        return {
            "id": row.id,
            "daily_record_id": row.daily_record_id,
            "systolic_pressure": row.systolic_pressure,
            "diastolic_pressure": row.diastolic_pressure,
            "fasting_glucose": _number(row.fasting_glucose),
            "postprandial_glucose": _number(row.postprandial_glucose),
            "weight_kg": _number(row.weight_kg),
            "demo_fields": row.demo_fields or [],
            "measured_at": row.measured_at.isoformat() if row.measured_at else None,
            "remark": row.remark or "",
        }

    @classmethod
    def get_vital(cls, record_id, user_id=1):
        row = VitalRecord.query.filter_by(daily_record_id=record_id, user_id=user_id).one_or_none()
        return cls.serialize_vital(row)

    @classmethod
    def update_vital(cls, record_id, payload, user_id=1):
        cls.lock_user(user_id)
        record = (
            DailyRecord.query.filter_by(id=record_id, user_id=user_id)
            .with_for_update()
            .one_or_none()
        )
        if record is None:
            return None, None
        if (
            "measured_at" in payload
            and _datetime(payload["measured_at"]).date() != record.record_date
        ):
            raise ValueError("测量日期与记录不符")
        row = (
            VitalRecord.query.filter_by(daily_record_id=record_id, user_id=user_id)
            .with_for_update()
            .one_or_none()
        )
        if row is None:
            row = VitalRecord(daily_record_id=record_id, user_id=user_id, created_at=_now())
            db.session.add(row)
        for key in (
            "systolic_pressure",
            "diastolic_pressure",
            "fasting_glucose",
            "postprandial_glucose",
            "weight_kg",
            "remark",
        ):
            if key in payload:
                setattr(row, key, payload[key])
        if row.demo_fields:
            row.demo_fields = [k for k in row.demo_fields if k not in payload]
        pressures = {"systolic_pressure", "diastolic_pressure"}
        if (
            pressures.intersection(payload)
            and not pressures.intersection(row.demo_fields or [])
            and row.systolic_pressure is not None
            and row.diastolic_pressure is not None
            and row.systolic_pressure <= row.diastolic_pressure
        ):
            db.session.rollback()
            raise ValueError("收缩压应大于舒张压，请核对输入")
        if "measured_at" in payload:
            row.measured_at = _datetime(payload["measured_at"])
        elif row.measured_at is None and record.record_date == _now().date():
            row.measured_at = _now()
        # Commit together with this user's alert changes.
        db.session.flush()
        db.session.refresh(row)
        return cls.serialize_record(record), cls.serialize_vital(row)

    @staticmethod
    def _foods(row):
        try:
            value = json.loads(row.food_text or "[]")
            if not isinstance(value, list):
                return []
            for index, item in enumerate(value):
                if not isinstance(item, dict):
                    value[index] = {}
                    continue
                info = item.get("estimate")
                if isinstance(info, dict) and (info.get("status") != "matched" or
                        info.get("method") == "fuzzy" or not str(item.get("amount") or "").strip()):
                    from app.services.nutrition import FIELDS
                    for field in FIELDS:
                        if field in (info.get("filled") or []):
                            item.pop(field, None)
            return value
        except (TypeError, ValueError):
            return []

    @classmethod
    def serialize_meal(cls, row):
        return {
            "id": row.id,
            "meal_type": row.meal_type,
            "meal_name": row.meal_name or MEAL_NAMES.get(row.meal_type, "加餐"),
            "foods": cls._foods(row),
        }

    @staticmethod
    def _nutrition(foods):
        totals = dict.fromkeys(("calories", "sugar", "fat", "salt"), Decimal(0))
        for food in foods:
            for key in totals:
                totals[key] += Decimal(str(food.get(key, 0) or 0))
        return {key: value.quantize(Decimal("0.01")) for key, value in totals.items()}

    @classmethod
    def _summary(cls, rows):
        from app.services.nutrition import summarize
        from app.services.insights import meal_insights
        items = [item for row in rows for item in (cls._foods(row) or [{}])]
        summary = summarize(items)
        summary["insights"] = meal_insights(items, summary)
        return summary

    @classmethod
    def nutrition_summary(cls, record_id, user_id=1):
        rows = MealRecord.query.filter_by(daily_record_id=record_id, user_id=user_id).all()
        return cls._summary(rows)

    @classmethod
    def get_meals(cls, record_id, user_id=1):
        rows = (
            MealRecord.query.filter_by(daily_record_id=record_id, user_id=user_id)
            .order_by(MealRecord.id)
            .all()
        )
        return {"meals": [cls.serialize_meal(row) for row in rows], "summary": cls._summary(rows)}

    @staticmethod
    def _invalidate_energy(record_id, user_id):
        from app.models.fitness import EnergyLog

        day = (
            db.session.query(DailyRecord.record_date)
            .filter_by(id=record_id, user_id=user_id)
            .scalar()
        )
        EnergyLog.query.filter_by(record_date=day, user_id=user_id, complete=True).update(
            {"complete": False}, synchronize_session=False
        )

    @classmethod
    def add_meal(cls, record_id, payload, user_id=1):
        cls.lock_user(user_id)
        if cls.get_by_id(record_id, user_id) is None:
            return None
        now = _now()
        foods = payload.get("foods", [])
        totals = cls._nutrition(foods)
        meal_type = payload.get("meal_type", "extra")
        row = MealRecord(
            daily_record_id=record_id,
            user_id=user_id,
            meal_type=meal_type,
            meal_name=payload.get("meal_name") or MEAL_NAMES.get(meal_type, "加餐"),
            food_text=json.dumps(foods, ensure_ascii=False),
            calories=totals["calories"],
            sugar_g=totals["sugar"],
            fat_g=totals["fat"],
            salt_g=totals["salt"],
            created_at=now,
            updated_at=now,
        )
        db.session.add(row)
        cls._invalidate_energy(record_id, user_id)
        db.session.commit()
        return cls.serialize_meal(row)

    @classmethod
    def update_meal(cls, meal_id, payload, user_id=1):
        cls.lock_user(user_id)
        row = (
            MealRecord.query.filter_by(id=meal_id, user_id=user_id).with_for_update().one_or_none()
        )
        if row is None:
            return None
        if "meal_type" in payload and row.meal_type != payload["meal_type"]:
            row.meal_type = payload["meal_type"]
            row.meal_name = MEAL_NAMES[row.meal_type]
        if "meal_name" in payload:
            row.meal_name = payload["meal_name"] or MEAL_NAMES[row.meal_type]
        if "foods" in payload:
            from app.services.nutrition import retain_unchanged
            foods = retain_unchanged(cls._foods(row), payload["foods"])
            if len(json.dumps(foods, ensure_ascii=False).encode("utf8")) > 65535:
                raise ValueError("食物明细过长")
            totals = cls._nutrition(foods)
            if any(total > Decimal("999999.99") for total in totals.values()):
                raise ValueError("合计超出范围")
            row.food_text = json.dumps(foods, ensure_ascii=False)
            row.calories = totals["calories"]
            row.sugar_g = totals["sugar"]
            row.fat_g = totals["fat"]
            row.salt_g = totals["salt"]
        row.updated_at = _now()
        cls._invalidate_energy(row.daily_record_id, user_id)
        db.session.commit()
        return cls.serialize_meal(row)

    @classmethod
    def delete_meal(cls, meal_id, user_id=1):
        cls.lock_user(user_id)
        row = (
            MealRecord.query.filter_by(id=meal_id, user_id=user_id).with_for_update().one_or_none()
        )
        if row is None:
            return False
        cls._invalidate_energy(row.daily_record_id, user_id)
        db.session.delete(row)
        db.session.commit()
        return True


def bootstrap_daily_data(store):
    """Import daily records, vitals and meals from the compatibility state."""
    if db.session.get(User, 1) is None:
        raise RuntimeError("User repository must be initialized before daily data")

    for source in store.daily_records_by_id.values():
        row = db.session.get(DailyRecord, int(source["id"]))
        if row is None:
            row = DailyRecord(id=int(source["id"]), user_id=int(source.get("user_id", 1)))
            db.session.add(row)
        row.record_date = _date(source["record_date"])
        row.completion_rate = source.get("completion_rate", 0)
        row.health_score = source.get("health_score")
        row.summary = source.get("summary")
        row.note = source.get("note", "")
        row.mood = source.get("mood", "")
        row.created_at = _datetime(source.get("created_at"))
        row.updated_at = _datetime(source.get("updated_at"))
    db.session.flush()

    for record_id, source in store.vitals_by_record_id.items():
        row = db.session.get(VitalRecord, int(source["id"]))
        if row is None:
            row = VitalRecord(id=int(source["id"]), daily_record_id=int(record_id), user_id=1)
            db.session.add(row)
        for key in (
            "systolic_pressure",
            "diastolic_pressure",
            "fasting_glucose",
            "postprandial_glucose",
            "weight_kg",
            "remark",
        ):
            if key in source:
                setattr(row, key, source[key])
        row.demo_fields = source.get("demo_fields")
        row.measured_at = _datetime(source.get("measured_at"))
        row.created_at = _datetime(source.get("created_at"), row.measured_at)

    for record_id, sources in store.meals_by_record_id.items():
        for source in sources:
            if db.session.get(MealRecord, int(source["id"])) is not None:
                continue
            foods = source.get("foods", [])
            totals = DailyRepository._nutrition(foods)
            db.session.add(
                MealRecord(
                    id=int(source["id"]),
                    daily_record_id=int(record_id),
                    user_id=1,
                    meal_type=source.get("meal_type", "extra"),
                    meal_name=source.get("meal_name")
                    or MEAL_NAMES.get(source.get("meal_type"), "加餐"),
                    food_text=json.dumps(foods, ensure_ascii=False),
                    calories=totals["calories"],
                    sugar_g=totals["sugar"],
                    fat_g=totals["fat"],
                    salt_g=totals["salt"],
                    created_at=_now(),
                    updated_at=_now(),
                )
            )
    db.session.commit()
