"""Record whose sessions each source imports (`sources.imported_by`).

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
    op.add_column("sources", sa.Column("imported_by", sa.Text(), nullable=True))
    # Sources a user added were imported on their behalf; root sources get their owner from
    # the root configuration when the worker next starts.
    op.execute(
        "UPDATE sources SET imported_by = created_by "
        "WHERE created_by NOT LIKE 'system:%' AND created_by NOT LIKE 'service:%'"
    )
    op.create_index("ix_sources_tenant_imported_by", "sources", ["tenant_id", "imported_by"])


def downgrade() -> None:
    op.drop_index("ix_sources_tenant_imported_by", table_name="sources")
    op.drop_column("sources", "imported_by")
