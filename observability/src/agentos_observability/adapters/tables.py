"""PostgreSQL schema of the observability database. Every tenant table is keyed by tenant_id first."""

from agentos_messaging.outbox import inbox_table
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    Date,
    DateTime,
    Index,
    Integer,
    MetaData,
    String,
    Table,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

metadata = MetaData()

event_inbox = inbox_table(metadata)

sessions = Table(
    "sessions",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("session_id", String(300), primary_key=True),
    Column("source", String(20), nullable=False),
    Column("revision", Integer, nullable=False),
    Column("project_label", String(200), nullable=True),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("ended_at", DateTime(timezone=True), nullable=True),
    Column("duration_ms", BigInteger, nullable=True),
    Column("message_count", Integer, nullable=False),
    Column("usage_record_count", Integer, nullable=False),
    Column("models", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("event_id", Uuid, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("source IN ('claude_code', 'codex', 'copilot')", name="ck_sessions_source"),
    Index("ix_sessions_tenant_time", "tenant_id", "started_at", "session_id"),
)

runs = Table(
    "runs",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("run_id", String(300), primary_key=True),
    Column("agent_id", Uuid, nullable=False),
    Column("agent_version", Integer, nullable=False),
    Column("status", String(12), nullable=False),
    Column("mode", String(12), nullable=False),
    Column("started_at", DateTime(timezone=True), nullable=False),
    Column("finished_at", DateTime(timezone=True), nullable=False),
    Column("duration_ms", BigInteger, nullable=False),
    Column("tool_call_count", Integer, nullable=True),
    Column("usage_ids", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("error_code", String(100), nullable=True),
    Column("event_id", Uuid, nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False),
    CheckConstraint(
        "status IN ('succeeded', 'failed', 'cancelled', 'timed_out')", name="ck_runs_status"
    ),
    CheckConstraint("duration_ms >= 0", name="ck_runs_duration"),
    Index("ix_runs_tenant_time", "tenant_id", "started_at", "run_id"),
    Index("ix_runs_tenant_agent", "tenant_id", "agent_id"),
)

usage_records = Table(
    "usage_records",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("usage_id", String(300), primary_key=True),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("source_kind", String(20), nullable=False),
    Column("producer", String(40), nullable=False),
    Column("provider", String(100), nullable=False),
    Column("model", String(200), nullable=False),
    Column("agent_id", Uuid, nullable=True),
    Column("agent_version", Integer, nullable=True),
    Column("run_id", String(300), nullable=True),
    Column("session_id", String(300), nullable=True),
    Column("simulated", Boolean, nullable=False),
    Column("input_uncached", BigInteger, nullable=True),
    Column("cache_read", BigInteger, nullable=True),
    Column("cache_write", BigInteger, nullable=True),
    Column("output", BigInteger, nullable=True),
    Column("reasoning", BigInteger, nullable=True),
    Column(
        "missing_categories",
        ARRAY(String(20)),
        nullable=False,
        server_default=text("'{}'::varchar[]"),
    ),
    Column("incomplete", Boolean, nullable=False, server_default=text("false")),
    Column("pricing_status", String(20), nullable=False),
    Column("ingested_via", String(10), nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False),
    CheckConstraint("ingested_via IN ('live', 'backfill')", name="ck_usage_records_via"),
    Index("ix_usage_records_tenant_time", "tenant_id", "occurred_at", "usage_id"),
    Index("ix_usage_records_tenant_run", "tenant_id", "run_id"),
    Index("ix_usage_records_tenant_session", "tenant_id", "session_id"),
)

telemetry_sources = Table(
    "telemetry_sources",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("source", String(20), primary_key=True),
    Column("first_event_at", DateTime(timezone=True), nullable=False),
    Column("last_event_at", DateTime(timezone=True), nullable=False),
    Column("last_received_at", DateTime(timezone=True), nullable=False),
)

skipped_periods = Table(
    "skipped_periods",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("stream", String(10), primary_key=True),
    Column("day", Date, primary_key=True),
    Column("reason", String(30), primary_key=True),
    Column("events", Integer, nullable=False),
    Column("first_occurred_at", DateTime(timezone=True), nullable=False),
    Column("last_occurred_at", DateTime(timezone=True), nullable=False),
    Column("first_skipped_at", DateTime(timezone=True), nullable=False),
    Column("last_skipped_at", DateTime(timezone=True), nullable=False),
    Column("recovered_by", Uuid, nullable=True),
    Column("recovered_at", DateTime(timezone=True), nullable=True),
    CheckConstraint("stream IN ('sessions', 'runs', 'usage')", name="ck_skipped_periods_stream"),
)

backfills = Table(
    "backfills",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("requested_by", Uuid, nullable=False),
    Column("from_at", DateTime(timezone=True), nullable=False),
    Column("until_at", DateTime(timezone=True), nullable=False),
    Column("status", String(12), nullable=False),
    Column("mode", String(12), nullable=False, server_default="incremental"),
    Column("sources", JSONB, nullable=False, server_default=text("'[]'::jsonb")),
    Column("inserted", Integer, nullable=False, server_default="0"),
    Column("duplicates", Integer, nullable=False, server_default="0"),
    Column("rejected", Integer, nullable=False, server_default="0"),
    Column("error_code", String(60), nullable=True),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("started_at", DateTime(timezone=True), nullable=True),
    Column("finished_at", DateTime(timezone=True), nullable=True),
    CheckConstraint(
        "status IN ('queued', 'running', 'completed', 'partial', 'failed', 'cancelled')",
        name="ck_backfills_status",
    ),
    CheckConstraint("mode IN ('incremental', 'full')", name="ck_backfills_mode"),
    Index("ix_backfills_tenant", "tenant_id", "created_at"),
    Index("ix_backfills_queue", "status", "created_at"),
)

consumer_heartbeats = Table(
    "consumer_heartbeats",
    metadata,
    Column("consumer", String(160), primary_key=True),
    Column("last_seen_at", DateTime(timezone=True), nullable=False),
)

dead_letters = Table(
    "dead_letters",
    metadata,
    Column("event_id", Uuid, primary_key=True),
    Column("consumer", String(160), primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("event_ref", String(120), nullable=False),
    Column("reason", String(120), nullable=False),
    Column("failed_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

export_checkpoints = Table(
    "export_checkpoints",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("source", String(40), primary_key=True),
    Column("backfill_id", Uuid, primary_key=True),
    Column("from_at", DateTime(timezone=True), nullable=False),
    Column("until_at", DateTime(timezone=True), nullable=False),
    Column("boundary", String(19), nullable=False),
    Column("as_of", DateTime(timezone=True), nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Index("ix_export_checkpoints_lookup", "tenant_id", "source", "created_at"),
)
