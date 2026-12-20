"""Read side: totals, breakdowns, drill-down to cost lines and data freshness."""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Row,
    String,
    and_,
    cast,
    exists,
    func,
    literal_column,
    select,
    tuple_,
)
from sqlalchemy.ext.asyncio import AsyncConnection

from agentos_finops.adapters.tables import (
    backfills,
    consumer_heartbeats,
    cost_lines,
    repricing_changes,
    repricings,
    skipped_periods,
    team_allocations,
)
from agentos_finops.application.ingest import USAGE_CONSUMER
from agentos_finops.domain.pricing import MISSING_TOKENS, TOKEN_CATEGORIES

DIMENSIONS = ("team", "agent", "model", "provider", "source", "session", "date")
UNASSIGNED_TEAM = "unassigned"
UNATTRIBUTED_AGENT = "unattributed"


@dataclass(frozen=True, slots=True)
class CostFilters:
    from_at: datetime
    until_at: datetime
    agent_id: UUID | None = None
    team: str | None = None
    provider: str | None = None
    model: str | None = None
    source: str | None = None
    basis: str | None = None
    simulated: bool | None = None
    imported_by: str | None = None

    def conditions(self, tenant_id: UUID) -> list[ColumnElement[bool]]:
        conditions: list[ColumnElement[bool]] = [
            cost_lines.c.tenant_id == tenant_id,
            cost_lines.c.occurred_at >= self.from_at,
            cost_lines.c.occurred_at < self.until_at,
        ]
        if self.agent_id is not None:
            conditions.append(cost_lines.c.agent_id == self.agent_id)
        if self.team is not None:
            assigned = select(team_allocations.c.agent_id).where(
                team_allocations.c.tenant_id == tenant_id,
                team_allocations.c.agent_id == cost_lines.c.agent_id,
            )
            if self.team == UNASSIGNED_TEAM:
                conditions.append(~exists(assigned))
            else:
                conditions.append(exists(assigned.where(team_allocations.c.team == self.team)))
        if self.provider is not None:
            conditions.append(cost_lines.c.provider == self.provider)
        if self.model is not None:
            conditions.append(cost_lines.c.model == self.model)
        if self.source is not None:
            conditions.append(cost_lines.c.source_kind == self.source)
        if self.basis is not None:
            conditions.append(cost_lines.c.basis == self.basis)
        if self.simulated is not None:
            conditions.append(cost_lines.c.simulated == self.simulated)
        if self.imported_by is not None:
            conditions.append(cost_lines.c.imported_by == self.imported_by)
        return conditions

    def fingerprint(self) -> str:
        values = {
            key: str(getattr(self, key)) if getattr(self, key) is not None else None
            for key in self.__dataclass_fields__
        }
        return hashlib.sha256(json.dumps(values, sort_keys=True).encode()).hexdigest()[:24]


@dataclass(slots=True)
class CurrencyAmounts:
    estimated: Decimal = Decimal(0)
    provider_reported: Decimal = Decimal(0)

    @property
    def total(self) -> Decimal:
        return self.estimated + self.provider_reported


@dataclass(slots=True)
class CostGroup:
    key: str
    records: int = 0
    estimated_records: int = 0
    provider_reported_records: int = 0
    missing_rate_records: int = 0
    missing_token_records: int = 0
    costs: dict[str, CurrencyAmounts] = field(default_factory=dict)
    tokens: dict[str, int] = field(default_factory=lambda: dict.fromkeys(TOKEN_CATEGORIES, 0))


def _key_expression(dimension: str) -> ColumnElement[Any]:
    if dimension == "team":
        return func.coalesce(team_allocations.c.team, literal_column(f"'{UNASSIGNED_TEAM}'"))
    if dimension == "agent":
        return func.coalesce(
            cast(cost_lines.c.agent_id, String), literal_column(f"'{UNATTRIBUTED_AGENT}'")
        )
    if dimension == "model":
        return cost_lines.c.provider + literal_column("'/'") + cost_lines.c.model
    if dimension == "provider":
        return cost_lines.c.provider
    if dimension == "source":
        return cost_lines.c.source_kind
    if dimension == "session":
        return func.coalesce(cost_lines.c.session_id, literal_column("''"))
    if dimension == "date":
        return func.to_char(
            func.timezone(literal_column("'UTC'"), cost_lines.c.occurred_at),
            literal_column("'YYYY-MM-DD'"),
        )
    raise ValueError(f"unknown dimension {dimension}")


async def aggregate(
    conn: AsyncConnection, tenant_id: UUID, filters: CostFilters, dimension: str | None
) -> list[CostGroup]:
    """Exact sums of stored line amounts (never re-rounded), split by currency and basis."""
    key = (_key_expression(dimension) if dimension else literal_column("'total'")).label("key")
    missing_tokens = func.coalesce(
        cost_lines.c.unpriced_reason.startswith(MISSING_TOKENS), False
    ).label("missing_tokens")
    group_by: list[Any] = [cost_lines.c.currency, cost_lines.c.basis, missing_tokens]
    if dimension:
        group_by.insert(0, key)
    query = (
        select(
            key,
            cost_lines.c.currency,
            cost_lines.c.basis,
            missing_tokens,
            func.count().label("records"),
            func.sum(cost_lines.c.amount).label("amount"),
            *[func.sum(cost_lines.c[category]).label(category) for category in TOKEN_CATEGORIES],
        )
        .select_from(
            cost_lines.outerjoin(
                team_allocations,
                and_(
                    team_allocations.c.tenant_id == cost_lines.c.tenant_id,
                    team_allocations.c.agent_id == cost_lines.c.agent_id,
                ),
            )
        )
        .where(*filters.conditions(tenant_id))
        .group_by(*group_by)
    )
    groups: dict[str, CostGroup] = {}
    for row in await conn.execute(query):
        group = groups.setdefault(row.key, CostGroup(key=row.key))
        group.records += row.records
        for category in TOKEN_CATEGORIES:
            group.tokens[category] += int(row._mapping[category] or 0)
        if row.basis == "unpriced":
            if row.missing_tokens:
                group.missing_token_records += row.records
            else:
                group.missing_rate_records += row.records
            continue
        amounts = group.costs.setdefault(row.currency, CurrencyAmounts())
        if row.basis == "estimated":
            group.estimated_records += row.records
            amounts.estimated += Decimal(row.amount)
        else:
            group.provider_reported_records += row.records
            amounts.provider_reported += Decimal(row.amount)
    return sorted(groups.values(), key=lambda group: group.key)


async def summarize(conn: AsyncConnection, tenant_id: UUID, filters: CostFilters) -> CostGroup:
    groups = await aggregate(conn, tenant_id, filters, None)
    return groups[0] if groups else CostGroup(key="total")


async def list_lines(
    conn: AsyncConnection,
    tenant_id: UUID,
    filters: CostFilters,
    after: tuple[datetime, str] | None,
    limit: int,
) -> Sequence[Row[Any]]:
    query = select(cost_lines).where(*filters.conditions(tenant_id))
    if after is not None:
        query = query.where(
            tuple_(cost_lines.c.occurred_at, cost_lines.c.usage_id) < tuple_(after[0], after[1])
        )
    query = query.order_by(cost_lines.c.occurred_at.desc(), cost_lines.c.usage_id.desc()).limit(
        limit
    )
    return (await conn.execute(query)).all()


async def get_line(
    conn: AsyncConnection, tenant_id: UUID, usage_id: str
) -> tuple[Row[Any], Sequence[Row[Any]]] | None:
    line = (
        await conn.execute(
            select(cost_lines).where(
                cost_lines.c.tenant_id == tenant_id, cost_lines.c.usage_id == usage_id
            )
        )
    ).first()
    if line is None:
        return None
    history = (
        await conn.execute(
            select(
                repricing_changes,
                repricings.c.created_at,
                repricings.c.reason,
                repricings.c.requested_by,
            )
            .join(repricings, repricings.c.id == repricing_changes.c.repricing_id)
            .where(
                repricing_changes.c.tenant_id == tenant_id,
                repricing_changes.c.usage_id == usage_id,
                repricings.c.tenant_id == tenant_id,
            )
            .order_by(repricings.c.created_at)
        )
    ).all()
    return line, history


@dataclass(frozen=True, slots=True)
class Freshness:
    as_of: datetime
    partial: bool
    missing_sources: list[str]
    consumer_last_seen_at: datetime | None
    last_received_at: datetime | None
    skipped_days_pending: int


async def freshness(
    conn: AsyncConnection, tenant_id: UUID, from_at: datetime, until_at: datetime, now: datetime
) -> Freshness:
    """`partial` is true when usage in the window is known to be missing: skipped while
    unlicensed and not yet recovered, or a backfill could not read a source."""
    heartbeat = (
        await conn.execute(
            select(consumer_heartbeats.c.last_seen_at).where(
                consumer_heartbeats.c.consumer == USAGE_CONSUMER
            )
        )
    ).scalar_one_or_none()
    last_received = (
        await conn.execute(
            select(func.max(cost_lines.c.received_at)).where(cost_lines.c.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    pending = (
        await conn.execute(
            select(func.count()).where(
                skipped_periods.c.tenant_id == tenant_id,
                skipped_periods.c.recovered_by.is_(None),
                skipped_periods.c.last_occurred_at >= from_at,
                skipped_periods.c.first_occurred_at < until_at,
            )
        )
    ).scalar_one()
    latest_backfill = (
        await conn.execute(
            select(backfills.c.sources)
            .where(
                backfills.c.tenant_id == tenant_id,
                backfills.c.status.in_(("completed", "partial", "failed")),
                backfills.c.from_at < until_at,
                backfills.c.until_at > from_at,
            )
            .order_by(backfills.c.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    missing = sorted(
        str(source["source"])
        for source in latest_backfill or []
        if source.get("status") != "completed"
    )
    return Freshness(
        as_of=heartbeat or last_received or now,
        partial=bool(pending) or bool(missing),
        missing_sources=missing,
        consumer_last_seen_at=heartbeat,
        last_received_at=last_received,
        skipped_days_pending=int(pending),
    )


async def skipped_days(conn: AsyncConnection, tenant_id: UUID, limit: int) -> Sequence[Row[Any]]:
    return (
        await conn.execute(
            select(skipped_periods)
            .where(skipped_periods.c.tenant_id == tenant_id)
            .order_by(skipped_periods.c.day.desc(), skipped_periods.c.reason)
            .limit(limit)
        )
    ).all()
