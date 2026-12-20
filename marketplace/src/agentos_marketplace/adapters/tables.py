from agentos_messaging.outbox import inbox_table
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

agent_projections = Table(
    "agent_projections",
    metadata,
    Column("tenant_id", Uuid, nullable=False),
    Column("agent_id", Uuid, nullable=False),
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
    Column("untrusted_fields", JSONB, nullable=False),
    Column("revision", Integer, nullable=False),
    Column("latest_version", Integer),
    Column("grants", JSONB, nullable=False),
    Column("versions", JSONB, nullable=False),
    Column("synced_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    PrimaryKeyConstraint("tenant_id", "agent_id"),
    Index("ix_agent_projections_tenant_name", "tenant_id", func.lower(Column("name"))),
)

listings = Table(
    "listings",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("agent_id", Uuid, nullable=False),
    Column("status", String(16), nullable=False),
    Column("category", String(20), nullable=False),
    Column("version", Integer),
    Column("published_by", Uuid, nullable=False),
    Column("published_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    Column("withdrawn_by", Uuid),
    Column("withdrawn_at", DateTime(timezone=True)),
    Column("withdrawal_reason", String(32)),
    UniqueConstraint("tenant_id", "agent_id", name="uq_listings_tenant_agent"),
    UniqueConstraint("tenant_id", "id", name="uq_listings_tenant_id"),
    Index("ix_listings_tenant_status", "tenant_id", "status"),
)

listing_members = Table(
    "listing_members",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("listing_id", Uuid, primary_key=True),
    Column("kind", String(8), primary_key=True),
    Column("user_id", Uuid, primary_key=True),
    ForeignKeyConstraint(["tenant_id", "listing_id"], ["listings.tenant_id", "listings.id"]),
)

listing_comments = Table(
    "listing_comments",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("listing_id", Uuid, primary_key=True),
    Column("id", Uuid, primary_key=True),
    Column("author_id", Uuid, nullable=False),
    Column("body", String(2000), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    ForeignKeyConstraint(["tenant_id", "listing_id"], ["listings.tenant_id", "listings.id"]),
    Index("ix_listing_comments_thread", "tenant_id", "listing_id", "created_at", "id"),
)

event_inbox = inbox_table(metadata)
