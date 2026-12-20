"""Store repeated manual health measurements by user and local date."""

import sqlalchemy as sa
from alembic import op

revision = "f10000000002"
down_revision = "f10000000001"
branch_labels = None
depends_on = None


def upgrade():
    bigint = sa.BigInteger().with_variant(sa.Integer(), "sqlite")
    op.create_table(
        "health_readings",
        sa.Column("id", bigint, primary_key=True, autoincrement=True),
        sa.Column("user_id", bigint, sa.ForeignKey("users.id"), nullable=False),
        sa.Column("reading_date", sa.Date(), nullable=False),
        sa.Column("reading_time", sa.String(5)),
        sa.Column("context", sa.String(20), nullable=False),
        sa.Column("systolic_pressure", sa.Integer()),
        sa.Column("diastolic_pressure", sa.Integer()),
        sa.Column("pulse", sa.Integer()),
        sa.Column("glucose", sa.Numeric(5, 3)),
        sa.Column("tc", sa.Numeric(5, 3)),
        sa.Column("tg", sa.Numeric(5, 3)),
        sa.Column("ldl", sa.Numeric(5, 3)),
        sa.Column("hdl", sa.Numeric(5, 3)),
        sa.Column("note", sa.String(500)),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), nullable=False),
    )
    op.create_index(
        "ix_health_readings_user_date_time",
        "health_readings",
        ["user_id", "reading_date", "reading_time"],
    )


def downgrade():
    op.drop_table("health_readings")
