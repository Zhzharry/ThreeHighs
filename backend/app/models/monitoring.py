"""Manual measurements. Daily vitals and report indicators remain in their own tables."""

from datetime import UTC, datetime

from app.extensions import db
from app.models.types import BIGINT


def _utc_now():
    return datetime.now(UTC).replace(tzinfo=None)


class HealthReading(db.Model):
    __tablename__ = "health_readings"

    id = db.Column(BIGINT, primary_key=True, autoincrement=True)
    user_id = db.Column(BIGINT, db.ForeignKey("users.id"), nullable=False)
    reading_date = db.Column(db.Date, nullable=False)
    reading_time = db.Column(db.String(5))
    context = db.Column(db.String(20), nullable=False)
    systolic_pressure = db.Column(db.Integer)
    diastolic_pressure = db.Column(db.Integer)
    pulse = db.Column(db.Integer)
    glucose = db.Column(db.Numeric(5, 3))
    tc = db.Column(db.Numeric(5, 3))
    tg = db.Column(db.Numeric(5, 3))
    ldl = db.Column(db.Numeric(5, 3))
    hdl = db.Column(db.Numeric(5, 3))
    note = db.Column(db.String(500))
    created_at = db.Column(db.DateTime, nullable=False, default=_utc_now)
    updated_at = db.Column(
        db.DateTime, nullable=False, default=_utc_now, onupdate=_utc_now
    )

    __table_args__ = (
        db.Index(
            "ix_health_readings_user_date_time",
            "user_id",
            "reading_date",
            "reading_time",
        ),
    )
