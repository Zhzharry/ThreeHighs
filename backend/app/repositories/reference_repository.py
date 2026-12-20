from __future__ import annotations

from datetime import datetime

from app.extensions import db
from app.models import Announcement, FoodItem, User

FOOD_NUTRIENT_COLUMNS = {
    "calories": "calories_per_100g",
    "carbs_g": "carbs_per_100g",
    "protein_g": "protein_per_100g",
    "fiber_g": "fiber_per_100g",
    "fat": "fat_per_100g",
    "sugar": "sugar_per_100g",
    "salt": "salt_per_100g",
}


def _now():
    return datetime.now().replace(microsecond=0)


def _food_values(payload):
    values = {key: payload[key] for key in ("name", "category", "unit") if key in payload}
    for field, column in FOOD_NUTRIENT_COLUMNS.items():
        if field in payload:
            values[column] = payload[field]
    return values


def _estimate_reason(row, data):
    # nutrition imports FOOD_NUTRIENT_COLUMNS, so defer this import until serialization.
    from app.services.nutrition import _local, key

    if _local(row) is not None:
        return ""
    if key(row.unit or "") not in ("100g", "100克"):
        return "计量单位非每 100 克"
    if all(data[field] is None for field in FOOD_NUTRIENT_COLUMNS):
        return "尚未填写营养值"
    return "演示数据待核实"


class FoodRepository:
    @staticmethod
    def serialize(row):
        data = {
            "id": row.id,
            "name": row.name,
            "category": row.category or "",
            "unit": row.unit,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }
        for field, column in FOOD_NUTRIENT_COLUMNS.items():
            value = getattr(row, column)
            data[field] = float(value) if value is not None else None
        data["estimate_reason"] = _estimate_reason(row, data)
        data["can_estimate"] = not data["estimate_reason"]
        return data

    @classmethod
    def list(cls, page, page_size, keyword=None):
        query = FoodItem.query
        if keyword:
            query = query.filter(FoodItem.name.contains(keyword))
        total = query.count()
        rows = (
            query.order_by(FoodItem.id.asc()).offset((page - 1) * page_size).limit(page_size).all()
        )
        return {
            "items": [cls.serialize(row) for row in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    @classmethod
    def create(cls, payload):
        now = _now()
        row = FoodItem(**_food_values(payload), created_at=now, updated_at=now)
        db.session.add(row)
        db.session.commit()
        return cls.serialize(row)

    @classmethod
    def update(cls, food_id, payload):
        row = db.session.get(FoodItem, food_id)
        if row is None:
            return None
        for column, value in _food_values(payload).items():
            setattr(row, column, value)
        row.updated_at = _now()
        db.session.commit()
        return cls.serialize(row)

    @staticmethod
    def delete(food_id):
        row = db.session.get(FoodItem, food_id)
        if row is None:
            return False
        db.session.delete(row)
        db.session.commit()
        return True

    @classmethod
    def batch_delete(cls, food_ids):
        existing = {row.id for row in FoodItem.query.filter(FoodItem.id.in_(food_ids)).all()}
        if existing:
            FoodItem.query.filter(FoodItem.id.in_(existing)).delete(synchronize_session=False)
            db.session.commit()
        processed_ids = [food_id for food_id in food_ids if food_id in existing]
        return {
            "requested_count": len(food_ids),
            "processed_count": len(processed_ids),
            "processed_ids": processed_ids,
            "missing_ids": [food_id for food_id in food_ids if food_id not in existing],
        }


class AnnouncementRepository:
    @staticmethod
    def serialize(row):
        return {
            "id": row.id,
            "title": row.title,
            "content": row.content,
            "is_published": row.publish_status == "published",
            "publish_status": row.publish_status,
            "created_at": row.created_at.isoformat() if row.created_at else None,
            "updated_at": row.updated_at.isoformat() if row.updated_at else None,
        }

    @classmethod
    def list(cls, page, page_size):
        query = Announcement.query
        total = query.count()
        rows = (
            query.order_by(Announcement.created_at.desc(), Announcement.id.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
            .all()
        )
        return {
            "items": [cls.serialize(row) for row in rows],
            "page": page,
            "page_size": page_size,
            "total": total,
        }

    @classmethod
    def create(cls, payload, created_by=None):
        now = _now()
        row = Announcement(
            title=payload["title"],
            content=payload["content"],
            publish_status="published" if payload.get("is_published") else "draft",
            created_by=created_by,
            created_at=now,
            updated_at=now,
        )
        db.session.add(row)
        db.session.commit()
        return cls.serialize(row)

    @classmethod
    def update(cls, announcement_id, payload):
        row = db.session.get(Announcement, announcement_id)
        if row is None:
            return None
        if "title" in payload:
            row.title = payload["title"]
        if "content" in payload:
            row.content = payload["content"]
        if "is_published" in payload:
            row.publish_status = "published" if payload["is_published"] else "draft"
        row.updated_at = _now()
        db.session.commit()
        return cls.serialize(row)

    @staticmethod
    def delete(announcement_id):
        row = db.session.get(Announcement, announcement_id)
        if row is None:
            return False
        db.session.delete(row)
        db.session.commit()
        return True

    @classmethod
    def batch_publish(cls, announcement_ids, is_published):
        rows = Announcement.query.filter(Announcement.id.in_(announcement_ids)).all()
        existing = {row.id for row in rows}
        now = _now()
        for row in rows:
            row.publish_status = "published" if is_published else "draft"
            row.updated_at = now
        if rows:
            db.session.commit()
        processed_ids = [item_id for item_id in announcement_ids if item_id in existing]
        return {
            "requested_count": len(announcement_ids),
            "processed_count": len(processed_ids),
            "processed_ids": processed_ids,
            "missing_ids": [item_id for item_id in announcement_ids if item_id not in existing],
        }


def bootstrap_reference_data(store):
    """Import first-version JSON data once when the domain tables are empty."""
    changed = False
    user = db.session.get(User, int(store.user["id"]))
    if user is None:
        user = User(
            id=int(store.user["id"]),
            openid=store.user.get("openid"),
            username=store.user.get("nickname") or store.user.get("username") or "演示用户",
            avatar_url=store.user.get("avatar_url", ""),
            phone=store.user.get("phone", ""),
            role=store.user.get("role", "user"),
            status=store.user.get("status", 1),
            created_at=_now(),
            updated_at=_now(),
        )
        db.session.add(user)
        db.session.flush()
        changed = True

    if FoodItem.query.count() == 0:
        for source in store.food_items.values():
            db.session.add(
                FoodItem(
                    id=source.get("id"),
                    **_food_values(source),
                    created_at=_now(),
                    updated_at=_now(),
                )
            )
        changed = True

    if Announcement.query.count() == 0:
        for source in store.announcements.values():
            db.session.add(
                Announcement(
                    id=source.get("id"),
                    title=source["title"],
                    content=source["content"],
                    publish_status=source.get("publish_status")
                    or ("published" if source.get("is_published") else "draft"),
                    created_by=None,
                    created_at=_now(),
                    updated_at=_now(),
                )
            )
        changed = True

    if changed:
        db.session.commit()
    return changed
