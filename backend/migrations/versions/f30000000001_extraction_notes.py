"""Keep processing provenance without persisting full OCR text."""
import sqlalchemy as sa
from alembic import op

revision = "f30000000001"
down_revision = "f20000000001"
branch_labels = depends_on = None


def upgrade():
    op.add_column("medical_reports", sa.Column("extraction_notes", sa.JSON(), nullable=True))


def downgrade():
    with op.batch_alter_table("medical_reports") as batch:
        batch.drop_column("extraction_notes")
