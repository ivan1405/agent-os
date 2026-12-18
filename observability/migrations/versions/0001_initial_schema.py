"""initial schema

Revision ID: 0001
Revises:
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "backfills",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("from_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("until_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column(
            "sources",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("inserted", sa.Integer(), server_default="0", nullable=False),
        sa.Column("duplicates", sa.Integer(), server_default="0", nullable=False),
        sa.Column("rejected", sa.Integer(), server_default="0", nullable=False),
        sa.Column("error_code", sa.String(length=60), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('queued', 'running', 'completed', 'partial', 'failed', 'cancelled')",
            name="ck_backfills_status",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_backfills_queue", "backfills", ["status", "created_at"], unique=False)
    op.create_index("ix_backfills_tenant", "backfills", ["tenant_id", "created_at"], unique=False)
    op.create_table(
        "consumer_heartbeats",
        sa.Column("consumer", sa.String(length=160), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("consumer"),
    )
    op.create_table(
        "dead_letters",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("consumer", sa.String(length=160), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("event_ref", sa.String(length=120), nullable=False),
        sa.Column("reason", sa.String(length=120), nullable=False),
        sa.Column(
            "failed_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.PrimaryKeyConstraint("event_id", "consumer"),
    )
    op.create_table(
        "event_inbox",
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("consumer", sa.String(length=160), nullable=False),
        sa.Column(
            "processed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("event_id", "consumer"),
    )
    op.create_table(
        "runs",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("run_id", sa.String(length=300), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("agent_version", sa.Integer(), nullable=False),
        sa.Column("status", sa.String(length=12), nullable=False),
        sa.Column("mode", sa.String(length=12), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("duration_ms", sa.BigInteger(), nullable=False),
        sa.Column("tool_call_count", sa.Integer(), nullable=True),
        sa.Column(
            "usage_ids",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("error_code", sa.String(length=100), nullable=True),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('succeeded', 'failed', 'cancelled', 'timed_out')", name="ck_runs_status"
        ),
        sa.CheckConstraint("duration_ms >= 0", name="ck_runs_duration"),
        sa.PrimaryKeyConstraint("tenant_id", "run_id"),
    )
    op.create_index("ix_runs_tenant_agent", "runs", ["tenant_id", "agent_id"], unique=False)
    op.create_index(
        "ix_runs_tenant_time", "runs", ["tenant_id", "started_at", "run_id"], unique=False
    )
    op.create_table(
        "sessions",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("session_id", sa.String(length=300), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("project_label", sa.String(length=200), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ended_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("duration_ms", sa.BigInteger(), nullable=True),
        sa.Column("message_count", sa.Integer(), nullable=False),
        sa.Column("usage_record_count", sa.Integer(), nullable=False),
        sa.Column(
            "models",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'[]'::jsonb"),
            nullable=False,
        ),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("source IN ('claude_code', 'codex')", name="ck_sessions_source"),
        sa.PrimaryKeyConstraint("tenant_id", "session_id"),
    )
    op.create_index(
        "ix_sessions_tenant_time",
        "sessions",
        ["tenant_id", "started_at", "session_id"],
        unique=False,
    )
    op.create_table(
        "skipped_periods",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("stream", sa.String(length=10), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("reason", sa.String(length=30), nullable=False),
        sa.Column("events", sa.Integer(), nullable=False),
        sa.Column("first_occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("first_skipped_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_skipped_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recovered_by", sa.Uuid(), nullable=True),
        sa.Column("recovered_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "stream IN ('sessions', 'runs', 'usage')", name="ck_skipped_periods_stream"
        ),
        sa.PrimaryKeyConstraint("tenant_id", "stream", "day", "reason"),
    )
    op.create_table(
        "telemetry_sources",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("first_event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_event_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_received_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id", "source"),
    )
    op.create_table(
        "usage_records",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("usage_id", sa.String(length=300), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_kind", sa.String(length=20), nullable=False),
        sa.Column("producer", sa.String(length=40), nullable=False),
        sa.Column("provider", sa.String(length=100), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=True),
        sa.Column("agent_version", sa.Integer(), nullable=True),
        sa.Column("run_id", sa.String(length=300), nullable=True),
        sa.Column("session_id", sa.String(length=300), nullable=True),
        sa.Column("simulated", sa.Boolean(), nullable=False),
        sa.Column("input_uncached", sa.BigInteger(), nullable=False),
        sa.Column("cache_read", sa.BigInteger(), nullable=False),
        sa.Column("cache_write", sa.BigInteger(), nullable=False),
        sa.Column("output", sa.BigInteger(), nullable=False),
        sa.Column("reasoning", sa.BigInteger(), nullable=True),
        sa.Column("pricing_status", sa.String(length=20), nullable=False),
        sa.Column("ingested_via", sa.String(length=10), nullable=False),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("ingested_via IN ('live', 'backfill')", name="ck_usage_records_via"),
        sa.PrimaryKeyConstraint("tenant_id", "usage_id"),
    )
    op.create_index(
        "ix_usage_records_tenant_run", "usage_records", ["tenant_id", "run_id"], unique=False
    )
    op.create_index(
        "ix_usage_records_tenant_session",
        "usage_records",
        ["tenant_id", "session_id"],
        unique=False,
    )
    op.create_index(
        "ix_usage_records_tenant_time",
        "usage_records",
        ["tenant_id", "occurred_at", "usage_id"],
        unique=False,
    )


def downgrade() -> None:
    op.drop_index("ix_usage_records_tenant_time", table_name="usage_records")
    op.drop_index("ix_usage_records_tenant_session", table_name="usage_records")
    op.drop_index("ix_usage_records_tenant_run", table_name="usage_records")
    op.drop_table("usage_records")
    op.drop_table("telemetry_sources")
    op.drop_table("skipped_periods")
    op.drop_index("ix_sessions_tenant_time", table_name="sessions")
    op.drop_table("sessions")
    op.drop_index("ix_runs_tenant_time", table_name="runs")
    op.drop_index("ix_runs_tenant_agent", table_name="runs")
    op.drop_table("runs")
    op.drop_table("event_inbox")
    op.drop_table("dead_letters")
    op.drop_table("consumer_heartbeats")
    op.drop_index("ix_backfills_tenant", table_name="backfills")
    op.drop_index("ix_backfills_queue", table_name="backfills")
    op.drop_table("backfills")
