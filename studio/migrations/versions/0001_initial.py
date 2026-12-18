"""Drafts and publications.

Revision ID: 0001
Revises:
"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision = "0001"
down_revision = None
branch_labels = None
depends_on = None

TS = sa.DateTime(timezone=True)


def upgrade() -> None:
    op.create_table(
        "drafts",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("seq", sa.BigInteger, sa.Identity(always=True), nullable=False, unique=True),
        sa.Column("tenant_id", sa.Uuid, nullable=False),
        sa.Column("created_by", sa.Uuid, nullable=False),
        sa.Column("updated_by", sa.Uuid, nullable=False),
        sa.Column("revision", sa.Integer, nullable=False),
        sa.Column("content", JSONB, nullable=False),
        sa.Column("agent_id", sa.Uuid),
        sa.Column("registration", JSONB),
        sa.Column("latest_version", sa.Integer),
        sa.Column("created_at", TS, nullable=False),
        sa.Column("updated_at", TS, nullable=False),
    )
    op.create_index("ix_drafts_tenant_seq", "drafts", ["tenant_id", "seq"])
    op.create_table(
        "publications",
        sa.Column("id", sa.Uuid, primary_key=True),
        sa.Column("tenant_id", sa.Uuid, nullable=False),
        sa.Column("draft_id", sa.Uuid, sa.ForeignKey("drafts.id"), nullable=False),
        sa.Column("idempotency_key", sa.String(128), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("fingerprint", sa.String(64), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("draft_revision", sa.Integer, nullable=False),
        sa.Column("reverted_from", sa.Integer),
        sa.Column("content", JSONB, nullable=False),
        sa.Column("registry_key", sa.String(64), nullable=False),
        sa.Column("registry_body", JSONB, nullable=False),
        sa.Column("agent_id", sa.Uuid),
        sa.Column("version", sa.Integer),
        sa.Column("digest", sa.String(80)),
        sa.Column("published_by", sa.Uuid, nullable=False),
        sa.Column("published_at", TS),
        sa.Column("created_at", TS, nullable=False),
        sa.UniqueConstraint("tenant_id", "draft_id", "idempotency_key", name="uq_publications_key"),
    )
    op.create_index(
        "ix_publications_draft_version", "publications", ["tenant_id", "draft_id", "version"]
    )


def downgrade() -> None:
    op.drop_table("publications")
    op.drop_table("drafts")
