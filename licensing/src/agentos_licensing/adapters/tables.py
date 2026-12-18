from agentos_messaging.outbox import outbox_table
from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_name)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)


def _timestamp(name: str, *, nullable: bool = False, default: bool = False) -> Column[object]:
    return Column(
        name,
        DateTime(timezone=True),
        nullable=nullable,
        server_default=func.now() if default else None,
    )


def _json(name: str, empty: str) -> Column[object]:
    return Column(name, JSONB, nullable=False, server_default=text(f"'{empty}'::jsonb"))


plans = Table(
    "plans",
    metadata,
    Column("id", String(63), primary_key=True),
    Column("name", String(120), nullable=False),
    Column("description", String(500), nullable=False, server_default=""),
    _json("entitlements", "[]"),
    _json("limits", "{}"),
    _timestamp("created_at", default=True),
    _timestamp("updated_at", default=True),
    CheckConstraint("id ~ '^[a-z][a-z0-9-]{0,62}$'", name="id_format"),
)

grants = Table(
    "grants",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("entitlement", String(63), nullable=False),
    Column("plan_id", String(63), ForeignKey("plans.id", ondelete="RESTRICT"), nullable=True),
    Column("status", String(16), nullable=False),
    _timestamp("valid_from", nullable=True),
    _timestamp("valid_until", nullable=True),
    _json("limits", "{}"),
    Column("reason", String(500), nullable=True),
    _timestamp("created_at", default=True),
    _timestamp("updated_at", default=True),
    Column("created_by", String(80), nullable=False),
    Column("updated_by", String(80), nullable=False),
    UniqueConstraint("tenant_id", "entitlement", name="uq_grants_tenant_id_entitlement"),
    CheckConstraint("status IN ('active', 'suspended', 'revoked', 'expired')", name="status_valid"),
    CheckConstraint(
        "valid_from IS NULL OR valid_until IS NULL OR valid_until > valid_from",
        name="window_valid",
    ),
    Index(
        "ix_grants_due_for_expiry",
        "valid_until",
        postgresql_where=text("status = 'active' AND valid_until IS NOT NULL"),
    ),
)

license_audit = Table(
    "license_audit",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("seq", BigInteger, Identity(always=True), nullable=False, unique=True),
    _timestamp("occurred_at", default=True),
    Column("actor", String(80), nullable=False),
    Column("action", String(32), nullable=False),
    Column("tenant_id", Uuid, nullable=True),
    Column("grant_id", Uuid, nullable=True),
    Column("plan_id", String(63), nullable=True),
    Column("entitlement", String(63), nullable=True),
    Column("from_status", String(16), nullable=True),
    Column("to_status", String(16), nullable=True),
    Column("reason", String(500), nullable=True),
    _json("details", "{}"),
    Index("ix_license_audit_tenant_id_occurred_at", "tenant_id", "occurred_at"),
    Index("ix_license_audit_grant_id", "grant_id"),
)

outbox = outbox_table(metadata)
