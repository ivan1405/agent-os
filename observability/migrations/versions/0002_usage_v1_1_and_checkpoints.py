"""usage.recorded.v1 1.1 (nullable token categories, missing categories, incomplete flag) and
export checkpoints for incremental backfill

Revision ID: 0002
Revises: 0001
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: str | None = "0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TOKEN_COLUMNS = ("input_uncached", "cache_read", "cache_write", "output")


def upgrade() -> None:
    for column in TOKEN_COLUMNS:
        op.alter_column("usage_records", column, existing_type=sa.BigInteger(), nullable=True)
    op.add_column(
        "usage_records",
        sa.Column(
            "missing_categories",
            postgresql.ARRAY(sa.String(length=20)),
            nullable=False,
            server_default=sa.text("'{}'::varchar[]"),
        ),
    )
    op.add_column(
        "usage_records",
        sa.Column("incomplete", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "backfills",
        sa.Column("mode", sa.String(length=12), nullable=False, server_default="incremental"),
    )
    op.create_check_constraint("ck_backfills_mode", "backfills", "mode IN ('incremental', 'full')")
    op.create_table(
        "export_checkpoints",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=40), nullable=False),
        sa.Column("backfill_id", sa.Uuid(), nullable=False),
        sa.Column("from_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("until_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("boundary", sa.String(length=19), nullable=False),
        sa.Column("as_of", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "source", "backfill_id"),
    )
    op.create_index(
        "ix_export_checkpoints_lookup",
        "export_checkpoints",
        ["tenant_id", "source", "created_at"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_export_checkpoints_lookup", table_name="export_checkpoints")
    op.drop_table("export_checkpoints")
    op.drop_constraint("ck_backfills_mode", "backfills", type_="check")
    op.drop_column("backfills", "mode")
    op.drop_column("usage_records", "incomplete")
    op.drop_column("usage_records", "missing_categories")
    # Fails while records with unreported categories exist: null is never rewritten as zero.
    for column in TOKEN_COLUMNS:
        op.alter_column("usage_records", column, existing_type=sa.BigInteger(), nullable=False)
