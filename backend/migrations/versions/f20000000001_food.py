"""Add optional carbohydrate, protein and dietary fiber values to custom foods."""

import sqlalchemy as sa
from alembic import op

revision = "f20000000001"
down_revision = "f10000000003"
branch_labels = depends_on = None

_COLUMNS = ("carbs_per_100g", "protein_per_100g", "fiber_per_100g")


def upgrade():
    with op.batch_alter_table("food_items") as batch:
        for name in _COLUMNS:
            batch.add_column(sa.Column(name, sa.Numeric(8, 2), nullable=True))


def downgrade():
    with op.batch_alter_table("food_items") as batch:
        for name in reversed(_COLUMNS):
            batch.drop_column(name)
