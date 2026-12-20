"""Persist per-login administrator sessions for server-side logout."""
from alembic import op
import sqlalchemy as sa

revision = "e2b0455df021"
down_revision = "d11e0731c490"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "admin_sessions",
        sa.Column("id", sa.String(32), primary_key=True),
        sa.Column("expires_at", sa.DateTime(), nullable=False),
    )
    op.create_index("ix_admin_sessions_expires_at", "admin_sessions", ["expires_at"])


def downgrade():
    op.drop_table("admin_sessions")
