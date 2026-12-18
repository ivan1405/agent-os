from agentos_messaging.outbox import inbox_table, outbox_table
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Index,
    Integer,
    MetaData,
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

policies = Table(
    "policies",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("name", String(120), nullable=False),
    Column("action", String(40), nullable=False),
    Column("scope", String(40), nullable=False),
    Column("require_passing_evaluation", Boolean, nullable=False),
    Column("evaluation_suite_id", Uuid, nullable=True),
    Column("enabled", Boolean, nullable=False),
    Column("revision", Integer, nullable=False),
    Column("created_by", Uuid, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("tenant_id", "action", "scope", name="uq_policies_tenant_action_scope"),
    Index("ix_policies_tenant_created", "tenant_id", "created_at", "id"),
)

approvals = Table(
    "approvals",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("agent_id", Uuid, nullable=False),
    Column("agent_version", Integer, nullable=False),
    Column("digest", String(71), nullable=True),
    Column("action", String(40), nullable=False),
    Column("scope", String(40), nullable=False),
    Column("status", String(16), nullable=False),
    Column("justification", Text, nullable=True),
    Column("requested_by", Uuid, nullable=False),
    Column("requested_at", DateTime(timezone=True), nullable=False),
    Column("decided_by", Uuid, nullable=True),
    Column("decided_at", DateTime(timezone=True), nullable=True),
    Column("decision_note", Text, nullable=True),
    Column("policy_id", Uuid, nullable=True),
    Column("policy_revision", Integer, nullable=True),
    Column("evaluation_id", Uuid, nullable=True),
    Column("evaluation_suite_id", Uuid, nullable=True),
    Column("evaluation_outcome", String(16), nullable=True),
    Column("evaluation_passed", Integer, nullable=True),
    Column("evaluation_failed", Integer, nullable=True),
    Column("evaluation_occurred_at", DateTime(timezone=True), nullable=True),
    Column("idempotency_key", String(100), nullable=True),
    Column("request_hash", String(64), nullable=True),
    CheckConstraint(
        "status IN ('pending', 'approved', 'rejected', 'revoked')", name="ck_approvals_status"
    ),
    Index(
        "uq_approvals_open",
        "tenant_id",
        "agent_id",
        "agent_version",
        "action",
        "scope",
        unique=True,
        postgresql_where=text("status IN ('pending', 'approved')"),
    ),
    Index(
        "uq_approvals_idempotency",
        "tenant_id",
        "idempotency_key",
        unique=True,
        postgresql_where=text("idempotency_key IS NOT NULL"),
    ),
    Index("ix_approvals_tenant_agent", "tenant_id", "agent_id", "agent_version"),
    Index("ix_approvals_tenant_requested", "tenant_id", "requested_at", "id"),
)

agent_versions = Table(
    "agent_versions",
    metadata,
    Column("tenant_id", Uuid, nullable=False),
    Column("agent_id", Uuid, nullable=False),
    Column("version", Integer, nullable=False),
    Column("digest", String(71), nullable=False),
    Column("kind", String(16), nullable=False),
    Column("published_by", Uuid, nullable=False),
    Column("published_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("tenant_id", "agent_id", "version", name="pk_agent_versions"),
)

evaluation_results = Table(
    "evaluation_results",
    metadata,
    Column("tenant_id", Uuid, nullable=False),
    Column("evaluation_id", Uuid, nullable=False),
    Column("agent_id", Uuid, nullable=False),
    Column("agent_version", Integer, nullable=False),
    Column("suite_id", Uuid, nullable=False),
    Column("outcome", String(16), nullable=False),
    Column("passed", Integer, nullable=False),
    Column("failed", Integer, nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    PrimaryKeyConstraint("tenant_id", "evaluation_id", name="pk_evaluation_results"),
    Index("ix_evaluation_results_version", "tenant_id", "agent_id", "agent_version"),
)

audit_events = Table(
    "audit_events",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("actor", String(80), nullable=False),
    Column("action", String(40), nullable=False),
    Column("resource_type", String(20), nullable=False),
    Column("resource_id", Uuid, nullable=False),
    Column("details", JSONB, nullable=False),
    Column("correlation_id", String(64), nullable=True),
    Index("ix_audit_events_tenant_occurred", "tenant_id", "occurred_at", "id"),
    Index("ix_audit_events_tenant_resource", "tenant_id", "resource_id"),
)

event_outbox = outbox_table(metadata)
event_inbox = inbox_table(metadata)
