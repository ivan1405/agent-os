"""PostgreSQL schema of the finops database. Every tenant table is keyed by tenant_id first."""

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
    Numeric,
    String,
    Table,
    UniqueConstraint,
    Uuid,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB

metadata = MetaData()

AMOUNT = Numeric(24, 12)
RATE = Numeric(20, 10)

event_inbox = inbox_table(metadata)

cost_lines = Table(
    "cost_lines",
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
    Column("run_id", String(200), nullable=True),
    Column("session_id", String(200), nullable=True),
    Column("simulated", Boolean, nullable=False),
    Column("imported_by", String(100), nullable=True),
    Column("initiated_by", String(100), nullable=True),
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
    Column("provider_reported_cost", AMOUNT, nullable=True),
    Column("provider_reported_currency", String(3), nullable=True),
    Column("producer_rate_version", String(200), nullable=True),
    Column("producer_estimated_cost", AMOUNT, nullable=True),
    Column("basis", String(20), nullable=False),
    Column("amount", AMOUNT, nullable=True),
    Column("currency", String(3), nullable=True),
    Column("price_version_id", Uuid, nullable=True),
    Column("rate_version", String(400), nullable=True),
    Column("components", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("unpriced_reason", String(60), nullable=True),
    Column("ingested_via", String(20), nullable=False),
    Column("received_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("priced_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("repricing_id", Uuid, nullable=True),
    CheckConstraint(
        "basis IN ('provider_reported', 'estimated', 'unpriced')", name="ck_cost_lines_basis"
    ),
    CheckConstraint(
        "(basis = 'unpriced') = (amount IS NULL) AND (amount IS NULL) = (currency IS NULL)",
        name="ck_cost_lines_amount",
    ),
    CheckConstraint("ingested_via IN ('live', 'backfill')", name="ck_cost_lines_via"),
    Index("ix_cost_lines_tenant_time", "tenant_id", "occurred_at", "usage_id"),
    Index("ix_cost_lines_tenant_agent", "tenant_id", "agent_id"),
    Index("ix_cost_lines_tenant_imported_by", "tenant_id", "imported_by", "occurred_at"),
)

price_versions = Table(
    "price_versions",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("provider", String(100), nullable=False),
    Column("model", String(200), nullable=False),
    Column("currency", String(3), nullable=False),
    Column("effective_from", DateTime(timezone=True), nullable=False),
    Column("revision", Integer, nullable=False),
    Column("rate_input_uncached", RATE, nullable=True),
    Column("rate_cache_read", RATE, nullable=True),
    Column("rate_cache_write", RATE, nullable=True),
    Column("rate_output", RATE, nullable=True),
    Column("note", String(500), nullable=True),
    Column("created_by", Uuid, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    UniqueConstraint(
        "tenant_id", "provider", "model", "effective_from", "revision", name="uq_price_versions"
    ),
    Index("ix_price_versions_lookup", "tenant_id", "provider", "model", "effective_from"),
)

team_allocations = Table(
    "team_allocations",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("agent_id", Uuid, primary_key=True),
    Column("team", String(80), nullable=False),
    Column("updated_by", Uuid, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

# People-to-team assignments: usage without an agent allocation (most imported sessions) is
# charged to the team of the person it was imported for or who started the run.
member_teams = Table(
    "member_teams",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("user_id", String(100), primary_key=True),
    Column("team", String(80), nullable=False),
    Column("updated_by", Uuid, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
)

budgets = Table(
    "budgets",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("name", String(120), nullable=False),
    Column("scope", String(10), nullable=False),
    Column("scope_value", String(200), nullable=True),
    Column("currency", String(3), nullable=False),
    Column("monthly_limit", AMOUNT, nullable=False),
    Column("thresholds", JSONB, nullable=False),
    Column("status", String(10), nullable=False, server_default="active"),
    Column("created_by", Uuid, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Column("updated_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    CheckConstraint("monthly_limit > 0", name="ck_budgets_limit"),
    CheckConstraint("status IN ('active', 'archived')", name="ck_budgets_status"),
    CheckConstraint(
        "scope IN ('tenant', 'team', 'agent', 'model', 'source')", name="ck_budgets_scope"
    ),
    UniqueConstraint("tenant_id", "name", name="uq_budgets_name"),
    Index("ix_budgets_tenant", "tenant_id", "status"),
)

budget_warnings = Table(
    "budget_warnings",
    metadata,
    Column("budget_id", Uuid, primary_key=True),
    Column("month", String(7), primary_key=True),
    Column("threshold", Integer, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("spend", AMOUNT, nullable=False),
    Column("monthly_limit", AMOUNT, nullable=False),
    Column("currency", String(3), nullable=False),
    Column("crossed_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Index("ix_budget_warnings_tenant_month", "tenant_id", "month"),
)

skipped_periods = Table(
    "skipped_periods",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("day", Date, primary_key=True),
    Column("reason", String(30), primary_key=True),
    Column("events", Integer, nullable=False),
    Column("first_occurred_at", DateTime(timezone=True), nullable=False),
    Column("last_occurred_at", DateTime(timezone=True), nullable=False),
    Column("first_skipped_at", DateTime(timezone=True), nullable=False),
    Column("last_skipped_at", DateTime(timezone=True), nullable=False),
    Column("recovered_by", Uuid, nullable=True),
    Column("recovered_at", DateTime(timezone=True), nullable=True),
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
    Index("ix_backfills_queue", "status", "created_at"),
    Index("ix_backfills_tenant", "tenant_id", "created_at"),
)

repricings = Table(
    "repricings",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("requested_by", Uuid, nullable=False),
    Column("reason", String(300), nullable=False),
    Column("from_at", DateTime(timezone=True), nullable=False),
    Column("until_at", DateTime(timezone=True), nullable=False),
    Column("provider", String(100), nullable=True),
    Column("model", String(200), nullable=True),
    Column("examined", Integer, nullable=False),
    Column("changed", Integer, nullable=False),
    Column("totals", JSONB, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    Index("ix_repricings_tenant", "tenant_id", "created_at"),
)

repricing_changes = Table(
    "repricing_changes",
    metadata,
    Column("repricing_id", Uuid, primary_key=True),
    Column("usage_id", String(300), primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("old_basis", String(20), nullable=False),
    Column("old_amount", AMOUNT, nullable=True),
    Column("old_currency", String(3), nullable=True),
    Column("old_rate_version", String(400), nullable=True),
    Column("new_basis", String(20), nullable=False),
    Column("new_amount", AMOUNT, nullable=True),
    Column("new_currency", String(3), nullable=True),
    Column("new_rate_version", String(400), nullable=True),
    Index("ix_repricing_changes_usage", "tenant_id", "usage_id"),
)

license_states = Table(
    "license_states",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("status", String(20), nullable=False),
    Column("grant_id", Uuid, nullable=False),
    Column("valid_from", DateTime(timezone=True), nullable=True),
    Column("valid_until", DateTime(timezone=True), nullable=True),
    Column("changed_at", DateTime(timezone=True), nullable=False),
    Column("event_id", Uuid, nullable=False),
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
