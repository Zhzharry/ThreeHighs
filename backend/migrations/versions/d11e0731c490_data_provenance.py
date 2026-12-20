"""Identify synthetic measurements and allow service-authored announcements."""
from alembic import op
import sqlalchemy as sa

revision = "d11e0731c490"
down_revision = "c69d2f4a8e10"
branch_labels = None
depends_on = None

old = sa.Enum("normal", "high", "low", "abnormal")
new = sa.Enum("normal", "high", "low", "abnormal", "unknown")


def upgrade():
    with op.batch_alter_table("announcements") as table:
        table.alter_column("created_by", existing_type=sa.BigInteger(), nullable=True)
    op.add_column("vital_records", sa.Column("demo_fields", sa.JSON(), nullable=True))
    with op.batch_alter_table("report_indicators") as table:
        table.alter_column("result_status", existing_type=old, type_=new, existing_nullable=False)


def downgrade():
    conn = op.get_bind()
    for sql in ("SELECT 1 FROM announcements WHERE created_by IS NULL",
                "SELECT 1 FROM report_indicators WHERE result_status='unknown'",
                "SELECT 1 FROM vital_records WHERE demo_fields IS NOT NULL"):
        if conn.execute(sa.text(sql)).first():
            raise RuntimeError("Cannot discard provenance or unreviewed data. Restore a pre-upgrade backup.")
    with op.batch_alter_table("report_indicators") as table:
        table.alter_column("result_status", existing_type=new, type_=old, existing_nullable=False)
    op.drop_column("vital_records", "demo_fields")
    with op.batch_alter_table("announcements") as table:
        table.alter_column("created_by", existing_type=sa.BigInteger(), nullable=False)
