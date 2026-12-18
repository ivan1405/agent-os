"""Why a listing was withdrawn (owner or revoked approval).

Revision ID: 0002
Revises: 0001
"""

import sqlalchemy as sa
from alembic import op

revision = "0002"
down_revision = "0001"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("listings", sa.Column("withdrawal_reason", sa.String(32)))


def downgrade() -> None:
    op.drop_column("listings", "withdrawal_reason")
