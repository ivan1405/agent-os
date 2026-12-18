from agentos_messaging.outbox import inbox_table, outbox_table
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Index,
    Integer,
    MetaData,
    Numeric,
    PrimaryKeyConstraint,
    String,
    Table,
    Text,
    UniqueConstraint,
    Uuid,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB

metadata = MetaData()

datasets = Table(
    "datasets",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("agent_id", Uuid, nullable=False),
    Column("name", String(120), nullable=False),
    Column("description", Text, nullable=True),
    Column("revision", Integer, nullable=False),
    Column("created_by", Uuid, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("tenant_id", "agent_id", "name", name="uq_datasets_tenant_agent_name"),
    Index("ix_datasets_tenant_created", "tenant_id", "created_at", "id"),
)

cases = Table(
    "cases",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("dataset_id", Uuid, nullable=False),
    Column("name", String(120), nullable=False),
    Column("input", JSONB, nullable=False),
    Column("check_kind", String(40), nullable=False),
    Column("check_version", Integer, nullable=False),
    Column("check", JSONB, nullable=False),
    Column("archived", Boolean, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("tenant_id", "dataset_id", "name", name="uq_cases_tenant_dataset_name"),
    Index("ix_cases_tenant_dataset", "tenant_id", "dataset_id", "created_at", "id"),
)

runs = Table(
    "runs",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("dataset_id", Uuid, nullable=False),
    Column("dataset_revision", Integer, nullable=False),
    Column("agent_id", Uuid, nullable=False),
    Column("agent_version", Integer, nullable=False),
    Column("agent_digest", String(71), nullable=True),
    Column("mode", String(16), nullable=False),
    Column("outcome", String(16), nullable=False),
    Column("total", Integer, nullable=False),
    Column("passed", Integer, nullable=False),
    Column("failed", Integer, nullable=False),
    Column("errored", Integer, nullable=False),
    Column("pass_rate", Numeric(5, 4), nullable=False),
    Column("created_by", Uuid, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("completed_at", DateTime(timezone=True), nullable=False),
    Column("idempotency_key", String(100), nullable=True),
    Column("request_hash", String(64), nullable=True),
    Index("ix_runs_tenant_created", "tenant_id", "created_at", "id"),
    Index("ix_runs_tenant_dataset_version", "tenant_id", "dataset_id", "agent_version"),
    Index(
        "uq_runs_idempotency",
        "tenant_id",
        "idempotency_key",
        unique=True,
        postgresql_where=text("idempotency_key IS NOT NULL"),
    ),
)

case_results = Table(
    "case_results",
    metadata,
    Column("tenant_id", Uuid, nullable=False),
    Column("run_id", Uuid, nullable=False),
    Column("case_id", Uuid, nullable=False),
    Column("position", Integer, nullable=False),
    Column("case_name", String(120), nullable=False),
    Column("status", String(16), nullable=False),
    Column("check_kind", String(40), nullable=False),
    Column("check_version", Integer, nullable=False),
    Column("issues", JSONB, nullable=False),
    Column("output_digest", String(71), nullable=True),
    PrimaryKeyConstraint("run_id", "case_id", name="pk_case_results"),
    Index("ix_case_results_tenant_run", "tenant_id", "run_id", "position"),
)

agent_versions = Table(
    "agent_versions",
    metadata,
    Column("tenant_id", Uuid, nullable=False),
    Column("agent_id", Uuid, nullable=False),
    Column("version", Integer, nullable=False),
    Column("digest", String(71), nullable=False),
    Column("published_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("tenant_id", "agent_id", "version", name="pk_agent_versions"),
)

event_outbox = outbox_table(metadata)
event_inbox = inbox_table(metadata)
