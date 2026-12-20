"""Store completed workouts and effective-dated weekly plans."""

import sqlalchemy as sa
from alembic import op

revision = "f10000000001"
down_revision = "e2b0455df021"
branch_labels = None
depends_on = None

BIGINT = sa.BigInteger().with_variant(sa.Integer(), "sqlite")


def upgrade():
    op.create_table(
        "workouts",
        sa.Column("id", BIGINT, primary_key=True, autoincrement=True),
        sa.Column("user_id", BIGINT, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("record_date", sa.Date(), nullable=False),
        sa.Column("name", sa.String(100), nullable=False),
        sa.Column("weight_kg", sa.Numeric(5, 2), nullable=False),
        sa.Column("duration_min", sa.Integer(), nullable=False),
        sa.Column("intensity", sa.String(16), nullable=False),
        sa.Column("distance_km", sa.Numeric(7, 3)),
        sa.Column("note", sa.String(500), nullable=False),
        sa.Column("exercises", sa.JSON(), nullable=False),
        sa.Column("volume_kg", sa.Numeric(14, 2), nullable=False),
        sa.Column("sets_count", sa.Integer(), nullable=False),
        sa.Column("met", sa.Numeric(4, 1), nullable=False),
        sa.Column("gross_kcal", sa.Numeric(9, 2), nullable=False),
        sa.Column("active_kcal", sa.Numeric(9, 2), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sqlite_autoincrement=True,
    )
    op.create_index(
        "ix_workouts_user_date_id", "workouts", ["user_id", "record_date", "id"]
    )
    op.create_table(
        "workout_plans",
        sa.Column("id", BIGINT, primary_key=True, autoincrement=True),
        sa.Column("user_id", BIGINT, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("effective_date", sa.Date(), nullable=False),
        sa.Column("items", sa.JSON(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
        sa.UniqueConstraint(
            "user_id", "effective_date", name="uq_workout_plans_user_date"
        ),
    )


def downgrade():
    op.drop_table("workout_plans")
    op.drop_table("workouts")
