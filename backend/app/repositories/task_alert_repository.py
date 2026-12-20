from __future__ import annotations

from datetime import date, datetime, timedelta

from app.extensions import db
from app.models import (
    DailyRecord,
    DailyTask,
    DailyTaskTemplate,
    DailyTaskTemplateItem,
    HealthAlert,
)


def _now():
    from app.services.demo_store import CN_TZ

    return datetime.now(CN_TZ).replace(tzinfo=None, microsecond=0)


def _date(value):
    return value if isinstance(value, date) else datetime.strptime(str(value), "%Y-%m-%d").date()


def _datetime(value):
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    return datetime.fromisoformat(str(value)).replace(tzinfo=None) if value else None


class TaskRepository:
    @staticmethod
    def _tasks(record_id, user_id, lock=False):
        query = DailyTask.query.filter_by(daily_record_id=record_id, user_id=user_id)
        if lock:
            query = query.populate_existing().with_for_update()
        return query.order_by(DailyTask.sort_order, DailyTask.id).all()

    @staticmethod
    def _serialize(row):
        return {
            "id": row.id,
            "task_name": row.task_name_snapshot,
            "is_done": bool(row.is_done),
            "completed_at": row.completed_at.isoformat() if row.completed_at else None,
            "sort_order": row.sort_order,
        }

    @classmethod
    def serialize_tasks(cls, record_id, user_id=1):
        return [cls._serialize(row) for row in cls._tasks(record_id, user_id)]

    @staticmethod
    def _template_for(record_date, user_id=1, lock=False):
        target = _date(record_date)
        query = DailyTaskTemplate.query.filter(
            DailyTaskTemplate.user_id == user_id,
            DailyTaskTemplate.effective_from <= target,
            db.or_(
                DailyTaskTemplate.effective_to.is_(None), DailyTaskTemplate.effective_to >= target
            ),
        )
        if lock:
            query = query.populate_existing().with_for_update()
        return query.order_by(
            DailyTaskTemplate.effective_from.desc(), DailyTaskTemplate.version_no.desc()
        ).first()

    @staticmethod
    def _items(template_id, lock=False):
        query = DailyTaskTemplateItem.query.filter_by(template_id=template_id)
        if lock:
            query = query.with_for_update()
        return query.order_by(DailyTaskTemplateItem.sort_order, DailyTaskTemplateItem.id).all()

    @classmethod
    def serialize_template(cls, template):
        if template is None:
            return {
                "template_id": None,
                "version_no": 0,
                "effective_from": None,
                "effective_to": None,
                "items": [],
            }
        return {
            "template_id": template.id,
            "version_no": template.version_no,
            "effective_from": template.effective_from.isoformat(),
            "effective_to": template.effective_to.isoformat() if template.effective_to else None,
            "items": [
                {"id": row.id, "task_name": row.task_name, "sort_order": row.sort_order}
                for row in cls._items(template.id)
            ],
        }

    @classmethod
    def current_template(cls, record_date, user_id=1):
        return cls.serialize_template(cls._template_for(record_date, user_id))

    @classmethod
    def _insert_template(cls, effective, items, user_id, current):
        # A backdated edit stops at the next scheduled version. On the same
        # day the highest version wins, without creating an inverted interval.
        versions = DailyTaskTemplate.query.filter_by(user_id=user_id)
        following = (
            versions.filter(DailyTaskTemplate.effective_from > effective)
            .order_by(DailyTaskTemplate.effective_from)
            .with_for_update()
            .first()
        )
        latest = versions.order_by(DailyTaskTemplate.version_no.desc()).with_for_update().first()
        now = _now()
        if current:
            current.effective_to = (
                effective - timedelta(days=1) if current.effective_from < effective else effective
            )
            current.is_active = False
            current.updated_at = now
        template = DailyTaskTemplate(
            user_id=user_id,
            version_no=latest.version_no + 1 if latest else 1,
            effective_from=effective,
            is_active=following is None,
            effective_to=following.effective_from - timedelta(days=1) if following else None,
            created_at=now,
            updated_at=now,
        )
        db.session.add(template)
        db.session.flush()
        for index, item in enumerate(items, 1):
            db.session.add(
                DailyTaskTemplateItem(
                    template_id=template.id,
                    task_name=item["task_name"],
                    sort_order=item.get("sort_order", index),
                    is_required=item.get("is_required", True),
                    created_at=now,
                )
            )
        db.session.flush()
        return template

    @classmethod
    def ensure_tasks(cls, record, template=None):
        """Caller holds the user lock and commits record, snapshot and rate together."""
        from collections import defaultdict, deque

        existing = cls._tasks(record.id, record.user_id, lock=True)
        if template is None:
            if existing:
                return [cls._serialize(row) for row in existing]
            template = cls._template_for(record.record_date, record.user_id, lock=True)
            if template is None:
                template = cls._insert_template(
                    record.record_date, [{"task_name": "晨间血压"}], record.user_id, None
                )
        by_name = defaultdict(deque)
        for row in existing:
            by_name[row.task_name_snapshot].append(row)
        rows = []
        now = _now()
        for item in cls._items(template.id, lock=True):
            matches = by_name[item.task_name]
            if matches:
                row = matches.popleft()
            else:
                row = DailyTask(
                    daily_record_id=record.id,
                    user_id=record.user_id,
                    record_date=record.record_date,
                    task_name_snapshot=item.task_name,
                    is_done=False,
                    created_at=now,
                )
                db.session.add(row)
            row.template_id = template.id
            row.template_item_id = item.id
            row.sort_order = item.sort_order
            row.updated_at = now
            rows.append(row)
        for unmatched in by_name.values():
            for row in unmatched:
                db.session.delete(row)
        cls._set_completion(record, rows)
        db.session.flush()
        return [cls._serialize(row) for row in rows]

    @classmethod
    def generate(cls, record_id, record_date=None, user_id=1):
        from app.repositories.daily_repository import DailyRepository

        DailyRepository.lock_user(user_id)
        record = (
            DailyRecord.query.filter_by(id=record_id, user_id=user_id)
            .with_for_update()
            .one_or_none()
        )
        if record is None:
            return None
        if record_date is not None and _date(record_date) != record.record_date:
            raise ValueError("date 与每日记录日期不一致")
        already_generated = (
            DailyTask.query.filter_by(daily_record_id=record_id, user_id=user_id)
            .with_for_update()
            .first()
        )
        count = 0 if already_generated else len(cls.ensure_tasks(record))
        db.session.commit()
        return count

    @classmethod
    def update_template(cls, effective_date, items, user_id=1, regenerate=True):
        from app.repositories.daily_repository import DailyRepository
        from app.services.demo_store import today_str

        DailyRepository.lock_user(user_id)
        effective = _date(effective_date)
        # A queued request can cross midnight while waiting for the lock.
        if effective.isoformat() != today_str():
            raise ValueError("只能修改今日模板")
        current = cls._template_for(effective, user_id, lock=True)
        if current and current.effective_from == effective:
            previous = [
                (row.task_name, row.sort_order) for row in cls._items(current.id, lock=True)
            ]
            requested = [
                (item["task_name"], item.get("sort_order", i)) for i, item in enumerate(items, 1)
            ]
            if previous == sorted(requested, key=lambda pair: pair[1]):
                db.session.commit()
                return current
        template = cls._insert_template(effective, items, user_id, current)
        if regenerate:
            record = (
                DailyRecord.query.filter_by(user_id=user_id, record_date=effective)
                .with_for_update()
                .one_or_none()
            )
            if record:
                cls.ensure_tasks(record, template)
        db.session.commit()
        return template

    @staticmethod
    def _set_completion(record, rows):
        record.completion_rate = (
            round(sum(bool(row.is_done) for row in rows) * 100 / len(rows)) if rows else 0
        )
        record.updated_at = _now()

    @classmethod
    def update_task(cls, task_id, is_done, user_id=1):
        from app.repositories.daily_repository import DailyRepository

        DailyRepository.lock_user(user_id)
        row = DailyTask.query.filter_by(id=task_id, user_id=user_id).with_for_update().one_or_none()
        if row is None:
            return None
        from app.services.demo_store import today_str

        if row.record_date.isoformat() != today_str():
            raise ValueError("只可修改今日待办")
        if row.is_done != is_done:
            row.is_done = is_done
            row.completed_at = _now() if is_done else None
            row.updated_at = _now()
            record = (
                DailyRecord.query.filter_by(id=row.daily_record_id, user_id=user_id)
                .with_for_update()
                .one()
            )
            cls._set_completion(record, cls._tasks(record.id, user_id, lock=True))
        result = cls._serialize(row)
        db.session.commit()
        return result


class AlertRepository:
    @staticmethod
    def list(record_date=None, user_id=1):
        query = HealthAlert.query.filter_by(user_id=user_id)
        if record_date:
            query = query.filter_by(record_date=_date(record_date))
        rows = query.order_by(HealthAlert.created_at.desc()).all()
        return [
            {
                "id": r.id,
                "alert_type": r.alert_type,
                "level": r.risk_level,
                "risk_level": r.risk_level,
                "title": r.title,
                "description": r.description,
                "content": r.content,
                "is_read": bool(r.is_read),
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]

    @staticmethod
    def mark_read(alert_id, user_id=1):
        row = HealthAlert.query.filter_by(id=alert_id, user_id=user_id).one_or_none()
        if not row:
            return False
        row.is_read = True
        db.session.commit()
        return True

    @staticmethod
    def sync_vitals(record, vitals, user_id=1):
        record_date = _date(record["record_date"])
        systolic = int(vitals.get("systolic_pressure") or 0)
        diastolic = int(vitals.get("diastolic_pressure") or 0)
        fasting = float(vitals.get("fasting_glucose") or 0)
        pressure = f"{systolic or '—'}/{diastolic or '—'}"
        rules = {
            "pressure": None
            if systolic < 130 and diastolic < 85
            else {
                "risk_level": "high" if systolic >= 160 or diastolic >= 100 else "medium",
                "title": "血压偏高" if systolic >= 140 or diastolic >= 90 else "血压需要关注",
                "description": f"当前血压 {pressure} mmHg，建议低盐饮食并按计划复测。",
                "content": f"血压 {pressure} mmHg，需要持续关注。",
            },
            "glucose": None
            if fasting < 6.1
            else {
                "risk_level": "high" if fasting >= 7.0 else "medium",
                "title": "空腹血糖偏高",
                "description": f"空腹血糖 {fasting:g} mmol/L，建议控制精制碳水并保持餐后活动。",
                "content": f"空腹血糖 {fasting:g} mmol/L，需要持续关注。",
            },
        }
        for alert_type, values in rules.items():
            row = (
                HealthAlert.query.filter_by(
                    user_id=user_id,
                    record_date=record_date,
                    alert_type=alert_type,
                    source_type="vital",
                )
                .with_for_update()
                .one_or_none()
            )
            if values is None:
                if row:
                    db.session.delete(row)
                continue
            if row is None:
                row = HealthAlert(
                    user_id=user_id,
                    alert_type=alert_type,
                    record_date=record_date,
                    source_type="vital",
                    source_id=vitals["id"],
                    is_read=False,
                    created_at=_now(),
                    **values,
                )
                db.session.add(row)
            else:
                changed = row.content != values["content"]
                for key, value in values.items():
                    setattr(row, key, value)
                row.source_id = vitals["id"]
                row.created_at = _now()
                if changed:
                    row.is_read = False
        db.session.commit()

    @staticmethod
    def count(user_id=None):
        query = HealthAlert.query
        if user_id is not None:
            query = query.filter_by(user_id=user_id)
        return query.count()


def bootstrap_task_alert_data(store):
    for source in store.task_templates:
        template = DailyTaskTemplate(
            id=source["id"],
            user_id=source.get("user_id", 1),
            version_no=source["version_no"],
            effective_from=_date(source["effective_from"]),
            effective_to=_date(source["effective_to"]) if source.get("effective_to") else None,
            is_active=source.get("is_active", True),
            created_at=_datetime(source.get("created_at")) or _now(),
            updated_at=_datetime(source.get("updated_at")) or _now(),
        )
        db.session.merge(template)
        for item in source.get("items", []):
            db.session.merge(
                DailyTaskTemplateItem(
                    id=item["id"],
                    template_id=source["id"],
                    task_name=item["task_name"],
                    sort_order=item.get("sort_order", 0),
                    is_required=item.get("is_required", True),
                    created_at=_datetime(item.get("created_at")) or _now(),
                )
            )
    db.session.flush()
    existing_record_ids = {row[0] for row in db.session.query(DailyRecord.id).all()}
    for record_id, sources in store.tasks_by_record_id.items():
        if int(record_id) not in existing_record_ids:
            continue
        for s in sources:
            db.session.merge(
                DailyTask(
                    id=s["id"],
                    daily_record_id=int(record_id),
                    user_id=s.get("user_id", 1),
                    record_date=_date(s["record_date"]),
                    template_id=s["template_id"],
                    template_item_id=s["template_item_id"],
                    task_name_snapshot=s["task_name_snapshot"],
                    is_done=s.get("is_done", False),
                    completed_at=_datetime(s.get("completed_at")),
                    sort_order=s.get("sort_order", 0),
                    created_at=_datetime(s.get("created_at")) or _now(),
                    updated_at=_datetime(s.get("updated_at")) or _now(),
                )
            )
    for s in store.alerts.values():
        db.session.merge(
            HealthAlert(
                id=s["id"],
                user_id=s.get("user_id", 1),
                alert_type=s.get("alert_type", "vital"),
                record_date=_date(s["date"]),
                source_type=s.get("source_type", "vital"),
                source_id=s.get("source_id"),
                title=s["title"],
                content=s["content"],
                description=s.get("description", s["content"]),
                risk_level=s.get("risk_level", s.get("level", "low")),
                is_read=s.get("is_read", False),
                created_at=_datetime(s.get("created_at")) or _now(),
            )
        )
    db.session.commit()
