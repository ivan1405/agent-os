"""Read side: totals, breakdowns, drill-down to cost lines and data freshness."""

import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Date,
    Row,
    String,
    cast,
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
)
from agentos_finops.application.attribution import (
    UNATTRIBUTED_PERSON,
    person_expression,
    team_expression,
)
from agentos_finops.application.ingest import USAGE_CONSUMER
from agentos_finops.domain.pricing import MISSING_TOKENS, TOKEN_CATEGORIES

DIMENSIONS = ("team", "person", "agent", "model", "provider", "source", "session", "date")
SPLITS = ("team", "person", "agent", "model", "provider", "source")
GRANULARITIES = ("day", "week", "month")
UNATTRIBUTED_AGENT = "unattributed"
OTHER_GROUP = "other"


@dataclass(frozen=True, slots=True)
class CostFilters:
    from_at: datetime
    until_at: datetime
    agent_id: UUID | None = None
    team: str | None = None
    provider: str | None = None
    model: str | None = None
    source: str | None = None
    assistants_only: bool = False
    basis: str | None = None
    simulated: bool | None = None
    imported_by: str | None = None
    person: str | None = None

    def conditions(self, tenant_id: UUID) -> list[ColumnElement[bool]]:
        conditions: list[ColumnElement[bool]] = [
            cost_lines.c.tenant_id == tenant_id,
            cost_lines.c.occurred_at >= self.from_at,
            cost_lines.c.occurred_at < self.until_at,
        ]
        if self.agent_id is not None:
            conditions.append(cost_lines.c.agent_id == self.agent_id)
        if self.team is not None:
            conditions.append(team_expression() == self.team)
        if self.person == UNATTRIBUTED_PERSON:
            conditions.append(person_expression().is_(None))
        elif self.person is not None:
            conditions.append(person_expression() == self.person)
        if self.provider is not None:
            conditions.append(cost_lines.c.provider == self.provider)
        if self.model is not None:
            conditions.append(cost_lines.c.model == self.model)
        if self.source is not None:
            conditions.append(cost_lines.c.source_kind == self.source)
        if self.assistants_only:
            conditions.append(cost_lines.c.source_kind.in_(("claude_code", "codex", "copilot")))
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
    splits: dict[str, "CostGroup"] | None = None

    def add(self, row: Row[Any]) -> None:
        self.records += row.records
        for category in TOKEN_CATEGORIES:
            self.tokens[category] += int(row._mapping[category] or 0)
        if row.basis == "unpriced":
            if row.missing_tokens:
                self.missing_token_records += row.records
            else:
                self.missing_rate_records += row.records
            return
        amounts = self.costs.setdefault(row.currency, CurrencyAmounts())
        if row.basis == "estimated":
            self.estimated_records += row.records
            amounts.estimated += Decimal(row.amount)
        else:
            self.provider_reported_records += row.records
            amounts.provider_reported += Decimal(row.amount)


def _key_expression(dimension: str) -> ColumnElement[Any]:
    if dimension == "team":
        return team_expression()
    if dimension == "person":
        return func.coalesce(person_expression(), literal_column(f"'{UNATTRIBUTED_PERSON}'"))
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


def _missing_tokens() -> ColumnElement[Any]:
    return func.coalesce(cost_lines.c.unpriced_reason.startswith(MISSING_TOKENS), False).label(
        "missing_tokens"
    )


def _totals() -> list[ColumnElement[Any]]:
    return [
        cost_lines.c.currency,
        cost_lines.c.basis,
        func.count().label("records"),
        func.sum(cost_lines.c.amount).label("amount"),
        *[func.sum(cost_lines.c[category]).label(category) for category in TOKEN_CATEGORIES],
    ]


async def aggregate(
    conn: AsyncConnection,
    tenant_id: UUID,
    filters: CostFilters,
    dimension: str | None,
    split: str | None = None,
) -> list[CostGroup]:
    """Exact sums of stored line amounts (never re-rounded), split by currency and basis.
    With `split`, each group also carries its sub-groups by that second dimension."""
    key = (_key_expression(dimension) if dimension else literal_column("'total'")).label("key")
    sub_key = (_key_expression(split) if split else literal_column("''")).label("sub_key")
    missing_tokens = _missing_tokens()
    group_by: list[Any] = [cost_lines.c.currency, cost_lines.c.basis, missing_tokens]
    if dimension:
        group_by.insert(0, key)
    if split:
        group_by.insert(0, sub_key)
    query = (
        select(key, sub_key, missing_tokens, *_totals())
        .where(*filters.conditions(tenant_id))
        .group_by(*group_by)
    )
    groups: dict[str, CostGroup] = {}
    for row in await conn.execute(query):
        group = groups.setdefault(row.key, CostGroup(key=row.key))
        group.add(row)
        if split:
            if group.splits is None:
                group.splits = {}
            group.splits.setdefault(row.sub_key, CostGroup(key=row.sub_key)).add(row)
    return sorted(groups.values(), key=lambda group: group.key)


async def aggregate_tenants(
    conn: AsyncConnection, from_at: datetime, until_at: datetime
) -> list[CostGroup]:
    """Platform operators only: per-tenant totals; keys are tenant ids."""
    missing_tokens = _missing_tokens()
    key = cast(cost_lines.c.tenant_id, String).label("key")
    query = (
        select(key, missing_tokens, *_totals())
        .where(cost_lines.c.occurred_at >= from_at, cost_lines.c.occurred_at < until_at)
        .group_by(key, cost_lines.c.currency, cost_lines.c.basis, missing_tokens)
    )
    groups: dict[str, CostGroup] = {}
    for row in await conn.execute(query):
        groups.setdefault(row.key, CostGroup(key=row.key)).add(row)
    return sorted(groups.values(), key=lambda group: group.key)


def period_start(moment: datetime, granularity: str) -> date:
    """UTC bucket start: the day, the ISO week's Monday or the month's first day."""
    day = moment.astimezone(UTC).date() if moment.tzinfo else moment.date()
    if granularity == "week":
        return day - timedelta(days=day.weekday())
    if granularity == "month":
        return day.replace(day=1)
    return day


def periods(from_at: datetime, until_at: datetime, granularity: str) -> list[date]:
    last = until_at - timedelta(microseconds=1)
    current, end = period_start(from_at, granularity), period_start(last, granularity)
    result: list[date] = []
    while current <= end:
        result.append(current)
        if granularity == "month":
            current = date(current.year + current.month // 12, current.month % 12 + 1, 1)
        else:
            current += timedelta(days=7 if granularity == "week" else 1)
    return result


@dataclass(slots=True)
class SeriesGroup:
    key: str
    records: int = 0
    unmetered_records: int = 0
    total: Decimal = Decimal(0)
    points: dict[date, tuple[int, Decimal]] = field(default_factory=dict)

    def add(self, period: date, records: int, amount: Decimal, unpriced: bool) -> None:
        self.records += records
        self.unmetered_records += records if unpriced else 0
        self.total += amount
        seen, spent = self.points.get(period, (0, Decimal(0)))
        self.points[period] = (seen + records, spent + amount)


@dataclass(frozen=True, slots=True)
class Series:
    currency: str | None
    periods: list[date]
    groups: list[SeriesGroup]
    other: SeriesGroup | None
    other_groups: int
    other_currency_records: int


async def series(
    conn: AsyncConnection,
    tenant_id: UUID,
    filters: CostFilters,
    granularity: str,
    dimension: str | None,
    top: int,
) -> Series:
    """Spend per UTC period, optionally one series per group of `dimension`. Amounts are in the
    currency with the most priced records; the top groups by that spend get their own series
    and the rest are folded into `other`."""
    period = cast(
        func.date_trunc(
            literal_column(f"'{granularity}'"),
            func.timezone(literal_column("'UTC'"), cost_lines.c.occurred_at),
        ),
        Date,
    ).label("period")
    key = (_key_expression(dimension) if dimension else literal_column("'total'")).label("key")
    query = (
        select(
            key,
            period,
            cost_lines.c.currency,
            func.count().label("records"),
            func.sum(cost_lines.c.amount).label("amount"),
        )
        .where(*filters.conditions(tenant_id))
        .group_by(*([key] if dimension else []), period, cost_lines.c.currency)
    )
    rows = (await conn.execute(query)).all()
    by_currency: dict[str, int] = {}
    for row in rows:
        if row.currency is not None:
            by_currency[row.currency] = by_currency.get(row.currency, 0) + row.records
    currency = min(by_currency, key=lambda code: (-by_currency[code], code), default=None)
    groups: dict[str, SeriesGroup] = {}
    other_currency_records = 0
    for row in rows:
        group = groups.setdefault(row.key, SeriesGroup(key=row.key))
        if row.currency is not None and row.currency != currency:
            other_currency_records += row.records
            group.add(row.period, row.records, Decimal(0), False)
            continue
        amount = Decimal(row.amount) if row.amount is not None else Decimal(0)
        group.add(row.period, row.records, amount, row.currency is None)
    ranked = sorted(groups.values(), key=lambda group: (-group.total, -group.records, group.key))
    other: SeriesGroup | None = None
    for group in ranked[top:]:
        other = other or SeriesGroup(key=OTHER_GROUP)
        for when, (records, amount) in group.points.items():
            other.add(when, records, amount, False)
        other.unmetered_records += group.unmetered_records
    return Series(
        currency=currency,
        periods=periods(filters.from_at, filters.until_at, granularity),
        groups=ranked[:top],
        other=other,
        other_groups=max(len(ranked) - top, 0),
        other_currency_records=other_currency_records,
    )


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
