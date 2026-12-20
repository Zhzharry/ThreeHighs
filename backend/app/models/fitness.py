"""Dated body measurements and opt-in energy ledger."""

from app.extensions import db
from app.models.types import BIGINT


class DatedUserData:
    id = db.Column(BIGINT, primary_key=True, autoincrement=True)
    user_id = db.Column(BIGINT, db.ForeignKey("users.id"), nullable=False)
    record_date = db.Column(db.Date, nullable=False)


class BodyMeasurement(DatedUserData, db.Model):
    __tablename__ = "body_measurements"
    __table_args__ = (db.UniqueConstraint("user_id", "record_date", name="uq_body_day"),)
    weight_kg = db.Column(db.Numeric(5, 2), nullable=False)
    height_cm = db.Column(db.Numeric(5, 2))
    waist_cm = db.Column(db.Numeric(5, 2))
    body_fat_pct = db.Column(db.Numeric(5, 2))


class WeightGoal(DatedUserData, db.Model):
    __tablename__ = "weight_goals"
    __table_args__ = (db.UniqueConstraint("user_id", "record_date", name="uq_goal_day"),)
    start_kg = db.Column(db.Numeric(5, 2))
    target_kg = db.Column(db.Numeric(5, 2))
    target_date = db.Column(db.Date)


class EnergyLog(DatedUserData, db.Model):
    __tablename__ = "energy_logs"
    __table_args__ = (db.UniqueConstraint("user_id", "record_date", name="uq_energy_day"),)
    baseline_kcal = db.Column(db.Numeric(7, 2))
    complete = db.Column(db.Boolean, nullable=False, default=False)
