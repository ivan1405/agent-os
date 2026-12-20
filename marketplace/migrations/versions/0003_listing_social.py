"""Marketplace engagements and comments.

Revision ID: 0003
Revises: 0002
"""

import sqlalchemy as sa
from alembic import op

revision = "0003"
down_revision = "0002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_unique_constraint("uq_listings_tenant_id", "listings", ["tenant_id", "id"])
    op.create_table(
        "listing_members",
        sa.Column("tenant_id", sa.Uuid, primary_key=True),
        sa.Column("listing_id", sa.Uuid, primary_key=True),
        sa.Column("kind", sa.String(8), primary_key=True),
        sa.Column("user_id", sa.Uuid, primary_key=True),
        sa.ForeignKeyConstraint(["tenant_id", "listing_id"], ["listings.tenant_id", "listings.id"]),
    )
    op.create_table(
        "listing_comments",
        sa.Column("tenant_id", sa.Uuid, primary_key=True),
        sa.Column("listing_id", sa.Uuid, primary_key=True),
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("author_id", sa.Uuid, nullable=False),
        sa.Column("body", sa.String(2000), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id", "listing_id"], ["listings.tenant_id", "listings.id"]),
    )
    op.create_index(
        "ix_listing_comments_thread",
        "listing_comments",
        ["tenant_id", "listing_id", "created_at", "id"],
    )


def downgrade() -> None:
    op.drop_table("listing_comments")
    op.drop_table("listing_members")
    op.drop_constraint("uq_listings_tenant_id", "listings", type_="unique")
