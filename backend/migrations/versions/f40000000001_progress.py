"""Private dated measurements and reusable food templates."""

import sqlalchemy as sa
from sqlalchemy.dialects.mysql import MEDIUMBLOB
from alembic import op

revision = "f40000000001"
down_revision = "f30000000001"


def keys():
    integer = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    return (
        sa.Column("id", integer, primary_key=True, autoincrement=True),
        sa.Column("user_id", integer, sa.ForeignKey("users.id"), nullable=False),
    )


def upgrade():
    op.add_column("workouts", sa.Column("grade_pct", sa.Numeric(5, 2)))
    op.add_column("workouts", sa.Column("heart_rate", sa.Integer()))
    op.create_index(
        "ix_report_owner_day", "medical_reports", ["user_id", "report_date", "id"]
    )
    op.create_index(
        "ix_report_owner_digest", "medical_reports", ["user_id", "ocr_doc_id"]
    )
    op.create_table(
        "report_jobs",
        sa.Column(
            "report_id",
            sa.BigInteger().with_variant(sa.Integer(), "sqlite"),
            sa.ForeignKey("medical_reports.id", ondelete="CASCADE"),
            primary_key=True,
        ),
        sa.Column("token", sa.String(32), nullable=False),
        sa.Column("started_at", sa.DateTime, nullable=False),
    )
    op.create_table(
        "body_details",
        *keys(),
        sa.Column("record_date", sa.Date, nullable=False),
        sa.Column("metrics", sa.JSON, nullable=False),
        sa.Column("photo", sa.LargeBinary().with_variant(MEDIUMBLOB(), "mysql")),
        sa.UniqueConstraint("user_id", "record_date", name="uq_detail_day"),
    )
    op.create_table(
        "meal_templates",
        *keys(),
        sa.Column("name", sa.String(60), nullable=False),
        sa.Column("foods", sa.JSON, nullable=False),
    )
    op.create_index("ix_meal_templates_user_id", "meal_templates", ["user_id"])


def downgrade():
    op.drop_index("ix_report_owner_digest", table_name="medical_reports")
    op.drop_index("ix_report_owner_day", table_name="medical_reports")
    with op.batch_alter_table("workouts") as batch:
        batch.drop_column("heart_rate")
        batch.drop_column("grade_pct")
    op.drop_table("report_jobs")
    op.drop_table("meal_templates")
    op.drop_table("body_details")
