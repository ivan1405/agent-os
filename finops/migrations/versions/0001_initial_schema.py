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
        "budget_warnings",
        sa.Column("budget_id", sa.Uuid(), nullable=False),
        sa.Column("month", sa.String(length=7), nullable=False),
        sa.Column("threshold", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("spend", sa.Numeric(precision=24, scale=12), nullable=False),
        sa.Column("monthly_limit", sa.Numeric(precision=24, scale=12), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column(
            "crossed_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("budget_id", "month", "threshold"),
    )
    op.create_index(
        "ix_budget_warnings_tenant_month", "budget_warnings", ["tenant_id", "month"], unique=False
    )
    op.create_table(
        "budgets",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("scope", sa.String(length=10), nullable=False),
        sa.Column("scope_value", sa.String(length=200), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("monthly_limit", sa.Numeric(precision=24, scale=12), nullable=False),
        sa.Column("thresholds", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("status", sa.String(length=10), server_default="active", nullable=False),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "scope IN ('tenant', 'team', 'agent', 'model', 'source')", name="ck_budgets_scope"
        ),
        sa.CheckConstraint("status IN ('active', 'archived')", name="ck_budgets_status"),
        sa.CheckConstraint("monthly_limit > 0", name="ck_budgets_limit"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "name", name="uq_budgets_name"),
    )
    op.create_index("ix_budgets_tenant", "budgets", ["tenant_id", "status"], unique=False)
    op.create_table(
        "consumer_heartbeats",
        sa.Column("consumer", sa.String(length=160), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint("consumer"),
    )
    op.create_table(
        "cost_lines",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("usage_id", sa.String(length=300), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("source_kind", sa.String(length=20), nullable=False),
        sa.Column("producer", sa.String(length=40), nullable=False),
        sa.Column("provider", sa.String(length=100), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=True),
        sa.Column("agent_version", sa.Integer(), nullable=True),
        sa.Column("run_id", sa.String(length=200), nullable=True),
        sa.Column("session_id", sa.String(length=200), nullable=True),
        sa.Column("simulated", sa.Boolean(), nullable=False),
        sa.Column("input_uncached", sa.BigInteger(), nullable=False),
        sa.Column("cache_read", sa.BigInteger(), nullable=False),
        sa.Column("cache_write", sa.BigInteger(), nullable=False),
        sa.Column("output", sa.BigInteger(), nullable=False),
        sa.Column("reasoning", sa.BigInteger(), nullable=True),
        sa.Column("provider_reported_cost", sa.Numeric(precision=24, scale=12), nullable=True),
        sa.Column("producer_rate_version", sa.String(length=200), nullable=True),
        sa.Column("producer_estimated_cost", sa.Numeric(precision=24, scale=12), nullable=True),
        sa.Column("basis", sa.String(length=20), nullable=False),
        sa.Column("amount", sa.Numeric(precision=24, scale=12), nullable=True),
        sa.Column("currency", sa.String(length=3), nullable=True),
        sa.Column("price_version_id", sa.Uuid(), nullable=True),
        sa.Column("rate_version", sa.String(length=400), nullable=True),
        sa.Column(
            "components",
            postgresql.JSONB(astext_type=sa.Text()),
            server_default=sa.text("'{}'::jsonb"),
            nullable=False,
        ),
        sa.Column("unpriced_reason", sa.String(length=60), nullable=True),
        sa.Column("ingested_via", sa.String(length=20), nullable=False),
        sa.Column(
            "received_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.Column(
            "priced_at", sa.DateTime(timezone=True), server_default=sa.text("now()"), nullable=False
        ),
        sa.Column("repricing_id", sa.Uuid(), nullable=True),
        sa.CheckConstraint(
            "(basis = 'unpriced') = (amount IS NULL) AND (amount IS NULL) = (currency IS NULL)",
            name="ck_cost_lines_amount",
        ),
        sa.CheckConstraint(
            "basis IN ('provider_reported', 'estimated', 'unpriced')", name="ck_cost_lines_basis"
        ),
        sa.CheckConstraint("ingested_via IN ('live', 'backfill')", name="ck_cost_lines_via"),
        sa.PrimaryKeyConstraint("tenant_id", "usage_id"),
    )
    op.create_index(
        "ix_cost_lines_tenant_agent", "cost_lines", ["tenant_id", "agent_id"], unique=False
    )
    op.create_index(
        "ix_cost_lines_tenant_time",
        "cost_lines",
        ["tenant_id", "occurred_at", "usage_id"],
        unique=False,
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
        "license_states",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("grant_id", sa.Uuid(), nullable=False),
        sa.Column("valid_from", sa.DateTime(timezone=True), nullable=True),
        sa.Column("valid_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("changed_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("event_id", sa.Uuid(), nullable=False),
        sa.PrimaryKeyConstraint("tenant_id"),
    )
    op.create_table(
        "price_versions",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("provider", sa.String(length=100), nullable=False),
        sa.Column("model", sa.String(length=200), nullable=False),
        sa.Column("currency", sa.String(length=3), nullable=False),
        sa.Column("effective_from", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("rate_input_uncached", sa.Numeric(precision=20, scale=10), nullable=True),
        sa.Column("rate_cache_read", sa.Numeric(precision=20, scale=10), nullable=True),
        sa.Column("rate_cache_write", sa.Numeric(precision=20, scale=10), nullable=True),
        sa.Column("rate_output", sa.Numeric(precision=20, scale=10), nullable=True),
        sa.Column("note", sa.String(length=500), nullable=True),
        sa.Column("created_by", sa.Uuid(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "tenant_id", "provider", "model", "effective_from", "revision", name="uq_price_versions"
        ),
    )
    op.create_index(
        "ix_price_versions_lookup",
        "price_versions",
        ["tenant_id", "provider", "model", "effective_from"],
        unique=False,
    )
    op.create_table(
        "repricing_changes",
        sa.Column("repricing_id", sa.Uuid(), nullable=False),
        sa.Column("usage_id", sa.String(length=300), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("old_basis", sa.String(length=20), nullable=False),
        sa.Column("old_amount", sa.Numeric(precision=24, scale=12), nullable=True),
        sa.Column("old_currency", sa.String(length=3), nullable=True),
        sa.Column("old_rate_version", sa.String(length=400), nullable=True),
        sa.Column("new_basis", sa.String(length=20), nullable=False),
        sa.Column("new_amount", sa.Numeric(precision=24, scale=12), nullable=True),
        sa.Column("new_currency", sa.String(length=3), nullable=True),
        sa.Column("new_rate_version", sa.String(length=400), nullable=True),
        sa.PrimaryKeyConstraint("repricing_id", "usage_id"),
    )
    op.create_index(
        "ix_repricing_changes_usage", "repricing_changes", ["tenant_id", "usage_id"], unique=False
    )
    op.create_table(
        "repricings",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("requested_by", sa.Uuid(), nullable=False),
        sa.Column("reason", sa.String(length=300), nullable=False),
        sa.Column("from_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("until_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("provider", sa.String(length=100), nullable=True),
        sa.Column("model", sa.String(length=200), nullable=True),
        sa.Column("examined", sa.Integer(), nullable=False),
        sa.Column("changed", sa.Integer(), nullable=False),
        sa.Column("totals", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_repricings_tenant", "repricings", ["tenant_id", "created_at"], unique=False)
    op.create_table(
        "skipped_periods",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("day", sa.Date(), nullable=False),
        sa.Column("reason", sa.String(length=30), nullable=False),
        sa.Column("events", sa.Integer(), nullable=False),
        sa.Column("first_occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("first_skipped_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_skipped_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("recovered_by", sa.Uuid(), nullable=True),
        sa.Column("recovered_at", sa.DateTime(timezone=True), nullable=True),
        sa.PrimaryKeyConstraint("tenant_id", "day", "reason"),
    )
    op.create_table(
        "team_allocations",
        sa.Column("tenant_id", sa.Uuid(), nullable=False),
        sa.Column("agent_id", sa.Uuid(), nullable=False),
        sa.Column("team", sa.String(length=80), nullable=False),
        sa.Column("updated_by", sa.Uuid(), nullable=False),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.PrimaryKeyConstraint("tenant_id", "agent_id"),
    )


def downgrade() -> None:
    op.drop_table("team_allocations")
    op.drop_table("skipped_periods")
    op.drop_index("ix_repricings_tenant", table_name="repricings")
    op.drop_table("repricings")
    op.drop_index("ix_repricing_changes_usage", table_name="repricing_changes")
    op.drop_table("repricing_changes")
    op.drop_index("ix_price_versions_lookup", table_name="price_versions")
    op.drop_table("price_versions")
    op.drop_table("license_states")
    op.drop_table("event_inbox")
    op.drop_table("dead_letters")
    op.drop_index("ix_cost_lines_tenant_time", table_name="cost_lines")
    op.drop_index("ix_cost_lines_tenant_agent", table_name="cost_lines")
    op.drop_table("cost_lines")
    op.drop_table("consumer_heartbeats")
    op.drop_index("ix_budgets_tenant", table_name="budgets")
    op.drop_table("budgets")
    op.drop_index("ix_budget_warnings_tenant_month", table_name="budget_warnings")
    op.drop_table("budget_warnings")
    op.drop_index("ix_backfills_tenant", table_name="backfills")
    op.drop_index("ix_backfills_queue", table_name="backfills")
    op.drop_table("backfills")
