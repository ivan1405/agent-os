"""PostgreSQL schema of the registry database. Every tenant table carries a non-null tenant_id."""

from agentos_messaging.outbox import outbox_table
from sqlalchemy import (
    Column,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    PrimaryKeyConstraint,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    func,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

agents = Table(
    "agents",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("kind", String(16), nullable=False),
    Column("name", String(120), nullable=False),
    Column("description", Text, nullable=False),
    Column("owner_id", Uuid, nullable=False),
    Column("team", String(80)),
    Column("tags", JSONB, nullable=False),
    Column("capabilities", JSONB, nullable=False),
    Column("provider", String(120)),
    Column("protocol", String(8)),
    Column("endpoint_url", String(500)),
    Column("visibility", String(16), nullable=False),
    Column("lifecycle", String(16), nullable=False),
    Column("provenance", JSONB, nullable=False),
    Column("revision", Integer, nullable=False),
    Column("latest_version", Integer),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("tenant_id", "id", name="uq_agents_tenant_id"),
    Index("ix_agents_tenant_created", "tenant_id", "created_at", "id"),
    Index("uq_agents_tenant_name", "tenant_id", func.lower(Column("name")), unique=True),
)

agent_grants = Table(
    "agent_grants",
    metadata,
    Column("tenant_id", Uuid, nullable=False),
    Column("agent_id", Uuid, nullable=False),
    Column("user_id", Uuid, nullable=False),
    Column("permission", String(16), nullable=False),
    Column("granted_by", Uuid, nullable=False),
    Column("granted_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("tenant_id", "agent_id", "user_id"),
    ForeignKeyConstraint(
        ["tenant_id", "agent_id"], ["agents.tenant_id", "agents.id"], ondelete="CASCADE"
    ),
    Index("ix_agent_grants_user", "tenant_id", "user_id"),
)

agent_versions = Table(
    "agent_versions",
    metadata,
    Column("tenant_id", Uuid, nullable=False),
    Column("agent_id", Uuid, nullable=False),
    Column("version", Integer, nullable=False),
    Column("status", String(16), nullable=False),
    Column("digest", String(71), nullable=False),
    Column("source", String(16), nullable=False),
    Column("snapshot", JSONB, nullable=False),
    Column("source_ref", JSONB),
    Column("published_by", Uuid, nullable=False),
    Column("published_at", DateTime(timezone=True), nullable=False),
    Column("withdrawn_at", DateTime(timezone=True)),
    Column("withdrawn_by", Uuid),
    Column("withdraw_reason", String(200)),
    PrimaryKeyConstraint("tenant_id", "agent_id", "version"),
    ForeignKeyConstraint(
        ["tenant_id", "agent_id"], ["agents.tenant_id", "agents.id"], ondelete="RESTRICT"
    ),
)

idempotency_keys = Table(
    "idempotency_keys",
    metadata,
    Column("tenant_id", Uuid, nullable=False),
    Column("scope", String(120), nullable=False),
    Column("key", String(128), nullable=False),
    Column("request_hash", String(64), nullable=False),
    Column("resource_id", Uuid),
    Column("resource_version", Integer),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("tenant_id", "scope", "key"),
)

card_imports = Table(
    "agent_card_imports",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("status", String(16), nullable=False),
    Column("card_digest", String(71), nullable=False),
    Column("proposal", JSONB, nullable=False),
    Column("warnings", JSONB, nullable=False),
    Column("created_by", Uuid, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("decided_by", Uuid),
    Column("decided_at", DateTime(timezone=True)),
    Column("agent_id", Uuid),
    Index("ix_agent_card_imports_tenant_created", "tenant_id", "created_at", "id"),
)

event_outbox = outbox_table(metadata)
