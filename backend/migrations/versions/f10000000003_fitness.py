"""Daily measurements, weight goals with effective dates and intake confirmation."""

from alembic import op
import sqlalchemy as sa

revision = "f10000000003"
down_revision = "f10000000002"
branch_labels = depends_on = None


def _create(name, constraint, *columns):
    key = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    op.create_table(
        name,
        sa.Column("id", key, primary_key=True, autoincrement=True),
        sa.Column("user_id", key, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("record_date", sa.Date(), nullable=False),
        *columns,
        sa.UniqueConstraint("user_id", "record_date", name=constraint),
    )


def upgrade():
    _create(
        "body_measurements",
        "uq_body_day",
        sa.Column("weight_kg", sa.Numeric(5, 2), nullable=False),
        sa.Column("height_cm", sa.Numeric(5, 2)),
        sa.Column("waist_cm", sa.Numeric(5, 2)),
        sa.Column("body_fat_pct", sa.Numeric(5, 2)),
    )
    _create(
        "weight_goals",
        "uq_goal_day",
        sa.Column("start_kg", sa.Numeric(5, 2)),
        sa.Column("target_kg", sa.Numeric(5, 2)),
        sa.Column("target_date", sa.Date()),
    )
    _create(
        "energy_logs",
        "uq_energy_day",
        sa.Column("baseline_kcal", sa.Numeric(7, 2)),
        sa.Column("complete", sa.Boolean(), nullable=False),
    )


def downgrade():
    for table in ("energy_logs", "weight_goals", "body_measurements"):
        op.drop_table(table)
