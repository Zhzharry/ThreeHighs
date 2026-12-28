from sqlalchemy.dialects.mysql import MEDIUMBLOB

from app.extensions import db
from app.models.types import BIGINT


class BodyDetail(db.Model):
    __tablename__ = "body_details"
    __table_args__ = (
        db.UniqueConstraint("user_id", "record_date", name="uq_detail_day"),
    )
    id = db.Column(BIGINT, primary_key=True, autoincrement=True)
    user_id = db.Column(BIGINT, db.ForeignKey("users.id"), nullable=False)
    record_date = db.Column(db.Date, nullable=False)
    metrics = db.Column(db.JSON, nullable=False)
    photo = db.Column(db.LargeBinary().with_variant(MEDIUMBLOB(), "mysql"))


class MealTemplate(db.Model):
    __tablename__ = "meal_templates"
    id = db.Column(BIGINT, primary_key=True, autoincrement=True)
    user_id = db.Column(BIGINT, db.ForeignKey("users.id"), index=True, nullable=False)
    name = db.Column(db.String(60), nullable=False)
    foods = db.Column(db.JSON, nullable=False)


class ReportJob(db.Model):
    __tablename__ = "report_jobs"
    report_id = db.Column(
        BIGINT,
        db.ForeignKey("medical_reports.id", ondelete="CASCADE"),
        primary_key=True,
    )
    token = db.Column(db.String(32), nullable=False)
    started_at = db.Column(db.DateTime, nullable=False)
