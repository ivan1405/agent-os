"""Who imported usage was imported for (`usage.recorded.v1` `source.imported_by`).

Revision ID: 0003
Revises: 0002
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "0003"
down_revision: str | None = "0002"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column("cost_lines", sa.Column("imported_by", sa.String(length=100), nullable=True))
    op.create_index(
        "ix_cost_lines_tenant_imported_by",
        "cost_lines",
        ["tenant_id", "imported_by", "occurred_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_cost_lines_tenant_imported_by", table_name="cost_lines")
    op.drop_column("cost_lines", "imported_by")
