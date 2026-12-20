"""Store cloud agent inventories separately from legacy reports."""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "0004"
down_revision = "0003"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("remote_connections", sa.Column("settings", postgresql.JSONB()))
    op.add_column("remote_connections", sa.Column("inventory", postgresql.JSONB()))
    op.execute(
        "UPDATE remote_connections SET next_sync_at = now(), last_sync_at = NULL, failure = NULL"
    )


def downgrade() -> None:
    op.drop_column("remote_connections", "inventory")
    op.drop_column("remote_connections", "settings")
