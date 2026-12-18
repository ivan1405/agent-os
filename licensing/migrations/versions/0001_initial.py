"""Plans, grants, append-only license audit and the event outbox.

Revision ID: 0001
Revises:
Create Date: 2026-12-18
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _ts(name: str, *, nullable: bool = False, default: bool = False) -> sa.Column[object]:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=nullable,
        server_default=sa.func.now() if default else None,
    )


def _json(name: str, empty: str) -> sa.Column[object]:
    return sa.Column(
        name, postgresql.JSONB(), nullable=False, server_default=sa.text(f"'{empty}'::jsonb")
    )


def upgrade() -> None:
    op.create_table(
        "plans",
        sa.Column("id", sa.String(63), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("description", sa.String(500), server_default="", nullable=False),
        _json("entitlements", "[]"),
        _json("limits", "{}"),
        _ts("created_at", default=True),
        _ts("updated_at", default=True),
        sa.CheckConstraint("id ~ '^[a-z][a-z0-9-]{0,62}$'", name="ck_plans_id_format"),
        sa.PrimaryKeyConstraint("id", name="pk_plans"),
    )
    op.create_table(
        "grants",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("entitlement", sa.String(63), nullable=False),
        sa.Column("plan_id", sa.String(63), nullable=True),
        sa.Column("status", sa.String(16), nullable=False),
        _ts("valid_from", nullable=True),
        _ts("valid_until", nullable=True),
        _json("limits", "{}"),
        sa.Column("reason", sa.String(500), nullable=True),
        _ts("created_at", default=True),
        _ts("updated_at", default=True),
        sa.Column("created_by", sa.String(80), nullable=False),
        sa.Column("updated_by", sa.String(80), nullable=False),
        sa.CheckConstraint(
            "status IN ('active', 'suspended', 'revoked', 'expired')",
            name="ck_grants_status_valid",
        ),
        sa.CheckConstraint(
            "valid_from IS NULL OR valid_until IS NULL OR valid_until > valid_from",
            name="ck_grants_window_valid",
        ),
        sa.ForeignKeyConstraint(
            ["plan_id"], ["plans.id"], name="fk_grants_plan_id_plans", ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("id", name="pk_grants"),
        sa.UniqueConstraint("tenant_id", "entitlement", name="uq_grants_tenant_id_entitlement"),
    )
    op.create_index(
        "ix_grants_due_for_expiry",
        "grants",
        ["valid_until"],
        postgresql_where=sa.text("status = 'active' AND valid_until IS NOT NULL"),
    )
    op.create_table(
        "license_audit",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("seq", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        _ts("occurred_at", default=True),
        sa.Column("actor", sa.String(80), nullable=False),
        sa.Column("action", sa.String(32), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=True),
        sa.Column("grant_id", sa.Uuid(), nullable=True),
        sa.Column("plan_id", sa.String(63), nullable=True),
        sa.Column("entitlement", sa.String(63), nullable=True),
        sa.Column("from_status", sa.String(16), nullable=True),
        sa.Column("to_status", sa.String(16), nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        _json("details", "{}"),
        sa.PrimaryKeyConstraint("id", name="pk_license_audit"),
        sa.UniqueConstraint("seq", name="uq_license_audit_seq"),
    )
    op.create_index(
        "ix_license_audit_tenant_id_occurred_at", "license_audit", ["tenant_id", "occurred_at"]
    )
    op.create_index("ix_license_audit_grant_id", "license_audit", ["grant_id"])
    op.execute(
        """
        CREATE FUNCTION license_audit_append_only() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION 'license_audit is append-only';
        END
        $$
        """
    )
    op.execute(
        "CREATE TRIGGER license_audit_no_change BEFORE UPDATE OR DELETE ON license_audit "
        "FOR EACH ROW EXECUTE FUNCTION license_audit_append_only()"
    )
    op.execute(
        "CREATE TRIGGER license_audit_no_truncate BEFORE TRUNCATE ON license_audit "
        "FOR EACH STATEMENT EXECUTE FUNCTION license_audit_append_only()"
    )
    op.create_table(
        "event_outbox",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("payload", postgresql.JSONB(), nullable=False),
        _ts("created_at", default=True),
        _ts("published_at", nullable=True),
        sa.PrimaryKeyConstraint("id", name="pk_event_outbox"),
    )
    op.create_index(
        "ix_event_outbox_unpublished",
        "event_outbox",
        ["created_at"],
        postgresql_where=sa.text("published_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_table("event_outbox")
    op.execute("DROP TABLE license_audit")
    op.execute("DROP FUNCTION license_audit_append_only()")
    op.drop_table("grants")
    op.drop_table("plans")
