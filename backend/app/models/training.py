"""One energy estimate per session and one weekly snapshot per effective day."""

from datetime import datetime

from app.extensions import db
from app.models.types import BIGINT


def _now():
    from app.services.demo_store import CN_TZ

    return datetime.now(CN_TZ).replace(tzinfo=None, microsecond=0)


class Workout(db.Model):
    __tablename__ = "workouts"
    __table_args__ = (
        db.Index("ix_workouts_user_date_id", "user_id", "record_date", "id"),
        {"sqlite_autoincrement": True},
    )

    id = db.Column(BIGINT, primary_key=True, autoincrement=True)
    user_id = db.Column(BIGINT, db.ForeignKey("users.id"), nullable=False)
    record_date = db.Column(db.Date, nullable=False)
    name = db.Column(db.String(100), nullable=False)
    weight_kg = db.Column(db.Numeric(5, 2), nullable=False)
    duration_min = db.Column(db.Integer, nullable=False)
    intensity = db.Column(db.String(16), nullable=False)
    distance_km = db.Column(db.Numeric(7, 3))
    note = db.Column(db.String(500), nullable=False, default="")
    exercises = db.Column(db.JSON, nullable=False)
    volume_kg = db.Column(db.Numeric(14, 2), nullable=False)
    sets_count = db.Column(db.Integer, nullable=False)
    met = db.Column(db.Numeric(4, 1), nullable=False)
    gross_kcal = db.Column(db.Numeric(9, 2), nullable=False)
    active_kcal = db.Column(db.Numeric(9, 2), nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=_now, onupdate=_now)
    grade_pct = db.Column(db.Numeric(5, 2))
    heart_rate = db.Column(db.Integer)


class WorkoutPlan(db.Model):
    __tablename__ = "workout_plans"
    __table_args__ = (
        db.UniqueConstraint(
            "user_id", "effective_date", name="uq_workout_plans_user_date"
        ),
    )

    id = db.Column(BIGINT, primary_key=True, autoincrement=True)
    user_id = db.Column(BIGINT, db.ForeignKey("users.id"), nullable=False)
    effective_date = db.Column(db.Date, nullable=False)
    items = db.Column(db.JSON, nullable=False)
    created_at = db.Column(db.DateTime, nullable=False, default=_now)
    updated_at = db.Column(db.DateTime, nullable=False, default=_now, onupdate=_now)
