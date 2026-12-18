from sqlalchemy import (
    BigInteger,
    Column,
    DateTime,
    ForeignKey,
    Identity,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()
TS = DateTime(timezone=True)

drafts = Table(
    "drafts",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("seq", BigInteger, Identity(always=True), nullable=False, unique=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("created_by", Uuid, nullable=False),
    Column("updated_by", Uuid, nullable=False),
    Column("revision", Integer, nullable=False),
    Column("content", JSONB, nullable=False),
    Column("agent_id", Uuid),
    # Registry agent registration fixed by the first publish, so retries send the same body.
    Column("registration", JSONB),
    Column("latest_version", Integer),
    Column("created_at", TS, nullable=False),
    Column("updated_at", TS, nullable=False),
    Index("ix_drafts_tenant_seq", "tenant_id", "seq"),
)

# One row per publish or revert request (idempotency key); `pending` until registry answers.
publications = Table(
    "publications",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("draft_id", Uuid, ForeignKey("drafts.id"), nullable=False),
    Column("idempotency_key", String(128), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("fingerprint", String(64), nullable=False),
    Column("state", String(16), nullable=False),
    Column("draft_revision", Integer, nullable=False),
    Column("reverted_from", Integer),
    Column("content", JSONB, nullable=False),
    Column("registry_key", String(64), nullable=False),
    Column("registry_body", JSONB, nullable=False),
    Column("agent_id", Uuid),
    Column("version", Integer),
    Column("digest", String(80)),
    Column("published_by", Uuid, nullable=False),
    Column("published_at", TS),
    Column("created_at", TS, nullable=False),
    UniqueConstraint("tenant_id", "draft_id", "idempotency_key", name="uq_publications_key"),
    Index("ix_publications_draft_version", "tenant_id", "draft_id", "version"),
)
