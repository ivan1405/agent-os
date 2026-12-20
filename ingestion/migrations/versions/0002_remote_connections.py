"""Add encrypted provider connections and their last aggregate report."""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "remote_connections",
        sa.Column("tenant_id", sa.Uuid(), primary_key=True),
        sa.Column("source_id", sa.Uuid(), primary_key=True),
        sa.Column("organization", sa.Text()),
        sa.Column("credential", sa.LargeBinary(), nullable=False),
        sa.Column(
            "next_sync_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("last_sync_at", sa.DateTime(timezone=True)),
        sa.Column("failure", sa.Text()),
        sa.Column("report", JSONB),
        sa.ForeignKeyConstraint(
            ("tenant_id", "source_id"), ("sources.tenant_id", "sources.id"), ondelete="CASCADE"
        ),
    )
    op.create_index("ix_remote_connections_due", "remote_connections", ["next_sync_at"])


def downgrade() -> None:
    op.drop_table("remote_connections")
