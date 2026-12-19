"""Read models over the projections. Every query is scoped to one tenant.

Filters: the date window applies to `started_at` of runs and sessions and to `occurred_at`
of usage records. `source` is the producing tool (`native` runtime runs, `claude_code`,
`codex`, `copilot`). `status` is a run status: it selects runs and the usage records of those runs;
imported sessions have no status and are excluded when it is set. `provider` and `model`
select usage records directly, runs that used them, and sessions with usage from them.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import (
    ColumnElement,
    Row,
    Select,
    and_,
    exists,
    false,
    func,
    literal,
    literal_column,
    select,
    tuple_,
)
from sqlalchemy.ext.asyncio import AsyncConnection

from agentos_observability.adapters.tables import (
    backfills,
    consumer_heartbeats,
    runs,
    sessions,
    skipped_periods,
    telemetry_sources,
    usage_records,
)
from agentos_observability.application.projections import CONSUMERS
from agentos_observability.domain.events import SOURCES
from agentos_observability.domain.metrics import (
    BucketState,
    Interval,
    TelemetryState,
    bucket_starts,
    bucket_state,
    ratio,
    success_denominator,
    telemetry_state,
)

Dimension = Literal["agent", "source", "provider", "model", "status"]
DIMENSIONS: tuple[Dimension, ...] = ("agent", "source", "provider", "model", "status")
UNATTRIBUTED = "unattributed"
TOKEN_FIELDS = ("input_uncached", "cache_read", "cache_write", "output", "reasoning")


@dataclass(frozen=True, slots=True)
class Filters:
    from_at: datetime
    until_at: datetime
    agent_id: UUID | None = None
    source: str | None = None
    provider: str | None = None
    model: str | None = None
    status: str | None = None
    run_id: str | None = None
    session_id: str | None = None
    telemetry: str | None = None

    def fingerprint(self) -> dict[str, str | None]:
        return {
            "from": self.from_at.isoformat(),
            "until": self.until_at.isoformat(),
            "agent_id": str(self.agent_id) if self.agent_id else None,
            "source": self.source,
            "provider": self.provider,
            "model": self.model,
            "status": self.status,
            "run_id": self.run_id,
            "session_id": self.session_id,
            "telemetry": self.telemetry,
        }


@dataclass(frozen=True, slots=True)
class RunMetrics:
    runs: int = 0
    succeeded: int = 0
    failed: int = 0
    cancelled: int = 0
    timed_out: int = 0
    p95_latency_ms: int | None = None

    @property
    def success_denominator(self) -> int:
        return success_denominator(self.succeeded, self.failed, self.timed_out)

    @property
    def success_rate(self) -> Any:
        return ratio(self.succeeded, self.success_denominator)


@dataclass(frozen=True, slots=True)
class UsageTotals:
    records: int = 0
    simulated_records: int = 0
    incomplete_records: int = 0
    tokens: dict[str, int] = field(default_factory=lambda: dict.fromkeys(TOKEN_FIELDS, 0))


@dataclass(frozen=True, slots=True)
class SessionTotals:
    sessions: int = 0
    messages: int = 0


@dataclass(frozen=True, slots=True)
class SourceTelemetry:
    source: str
    state: TelemetryState
    first_event_at: datetime | None
    last_event_at: datetime | None
    last_received_at: datetime | None
    records_in_window: int


@dataclass(frozen=True, slots=True)
class Freshness:
    as_of: datetime
    consumer_last_seen_at: datetime | None
    last_received_at: datetime | None
    partial: bool
    skipped_days_pending: int


@dataclass(frozen=True, slots=True)
class Overview:
    runs: RunMetrics
    usage: UsageTotals
    sessions: SessionTotals
    sources: list[SourceTelemetry]
    freshness: Freshness


@dataclass(frozen=True, slots=True)
class TrendBucket:
    start: datetime
    end: datetime
    state: BucketState
    runs: RunMetrics
    usage: UsageTotals
    sessions: SessionTotals


@dataclass(frozen=True, slots=True)
class BreakdownItem:
    key: str
    usage: UsageTotals | None
    runs: RunMetrics | None


# --- filter predicates -------------------------------------------------------------------


def run_where(tenant_id: UUID, f: Filters) -> list[ColumnElement[bool]]:
    c = runs.c
    where: list[ColumnElement[bool]] = [
        c.tenant_id == tenant_id,
        c.started_at >= f.from_at,
        c.started_at < f.until_at,
    ]
    if f.agent_id is not None:
        where.append(c.agent_id == f.agent_id)
    if f.status is not None:
        where.append(c.status == f.status)
    if f.run_id is not None:
        where.append(c.run_id == f.run_id)
    if (f.source is not None and f.source != "native") or f.session_id is not None:
        where.append(false())
    used: list[ColumnElement[bool]] = []
    if f.provider is not None:
        used.append(usage_records.c.provider == f.provider)
    if f.model is not None:
        used.append(usage_records.c.model == f.model)
    if used:
        where.append(
            exists(
                select(literal(1)).where(
                    usage_records.c.tenant_id == c.tenant_id,
                    usage_records.c.run_id == c.run_id,
                    *used,
                )
            )
        )
    return where


def usage_where(
    tenant_id: UUID, f: Filters, *, with_source: bool = True
) -> list[ColumnElement[bool]]:
    c = usage_records.c
    where: list[ColumnElement[bool]] = [
        c.tenant_id == tenant_id,
        c.occurred_at >= f.from_at,
        c.occurred_at < f.until_at,
    ]
    if f.agent_id is not None:
        where.append(c.agent_id == f.agent_id)
    if with_source and f.source is not None:
        where.append(c.source_kind == f.source)
    if f.provider is not None:
        where.append(c.provider == f.provider)
    if f.model is not None:
        where.append(c.model == f.model)
    if f.run_id is not None:
        where.append(c.run_id == f.run_id)
    if f.session_id is not None:
        where.append(c.session_id == f.session_id)
    if f.telemetry is not None:
        where.append(c.incomplete.is_(f.telemetry == "incomplete"))
    if f.status is not None:
        where.append(
            exists(
                select(literal(1)).where(
                    runs.c.tenant_id == c.tenant_id,
                    runs.c.run_id == c.run_id,
                    runs.c.status == f.status,
                )
            )
        )
    return where


def session_where(
    tenant_id: UUID, f: Filters, *, with_source: bool = True
) -> list[ColumnElement[bool]]:
    c = sessions.c
    where: list[ColumnElement[bool]] = [
        c.tenant_id == tenant_id,
        c.started_at >= f.from_at,
        c.started_at < f.until_at,
    ]
    if f.agent_id is not None or f.status is not None or f.run_id is not None:
        where.append(false())
    if with_source and f.source is not None:
        where.append(c.source == f.source)
    if f.session_id is not None:
        where.append(c.session_id == f.session_id)
    if f.model is not None:
        where.append(c.models.contains([f.model]))
    if f.provider is not None:
        where.append(
            exists(
                select(literal(1)).where(
                    usage_records.c.tenant_id == c.tenant_id,
                    usage_records.c.session_id == c.session_id,
                    usage_records.c.provider == f.provider,
                )
            )
        )
    return where


# --- aggregate columns -------------------------------------------------------------------


def _run_columns() -> list[Any]:
    c = runs.c
    return [
        func.count().label("runs"),
        func.count().filter(c.status == "succeeded").label("succeeded"),
        func.count().filter(c.status == "failed").label("failed"),
        func.count().filter(c.status == "cancelled").label("cancelled"),
        func.count().filter(c.status == "timed_out").label("timed_out"),
        func.percentile_disc(0.95).within_group(c.duration_ms.asc()).label("p95"),
    ]


def _run_metrics(row: Any) -> RunMetrics:
    m = row._mapping
    return RunMetrics(
        runs=m["runs"],
        succeeded=m["succeeded"],
        failed=m["failed"],
        cancelled=m["cancelled"],
        timed_out=m["timed_out"],
        p95_latency_ms=None if m["p95"] is None else int(m["p95"]),
    )


def _usage_columns() -> list[Any]:
    c = usage_records.c
    return [
        func.count().label("records"),
        func.count().filter(c.simulated.is_(True)).label("simulated_records"),
        func.count().filter(c.incomplete.is_(True)).label("incomplete_records"),
        *(func.coalesce(func.sum(c[name]), 0).label(name) for name in TOKEN_FIELDS),
    ]


def _usage_totals(row: Any) -> UsageTotals:
    m = row._mapping
    return UsageTotals(
        records=m["records"],
        simulated_records=m["simulated_records"],
        incomplete_records=m["incomplete_records"],
        tokens={name: int(m[name]) for name in TOKEN_FIELDS},
    )


def _session_columns() -> list[Any]:
    return [
        func.count().label("sessions"),
        func.coalesce(func.sum(sessions.c.message_count), 0).label("messages"),
    ]


def _session_totals(row: Any) -> SessionTotals:
    m = row._mapping
    return SessionTotals(sessions=m["sessions"], messages=int(m["messages"]))


async def run_metrics(conn: AsyncConnection, tenant_id: UUID, f: Filters) -> RunMetrics:
    row = (await conn.execute(select(*_run_columns()).where(*run_where(tenant_id, f)))).one()
    return _run_metrics(row)


async def usage_totals(conn: AsyncConnection, where: Sequence[ColumnElement[bool]]) -> UsageTotals:
    row = (await conn.execute(select(*_usage_columns()).where(*where))).one()
    return _usage_totals(row)


async def session_totals(conn: AsyncConnection, tenant_id: UUID, f: Filters) -> SessionTotals:
    row = (
        await conn.execute(select(*_session_columns()).where(*session_where(tenant_id, f)))
    ).one()
    return _session_totals(row)


# --- freshness and telemetry -------------------------------------------------------------


async def pending_skipped_days(
    conn: AsyncConnection, tenant_id: UUID, from_at: datetime, until_at: datetime
) -> set[date]:
    rows = await conn.execute(
        select(skipped_periods.c.day)
        .where(
            skipped_periods.c.tenant_id == tenant_id,
            skipped_periods.c.recovered_at.is_(None),
            skipped_periods.c.day >= from_at.astimezone(UTC).date(),
            skipped_periods.c.day <= (until_at - timedelta(microseconds=1)).astimezone(UTC).date(),
        )
        .distinct()
    )
    return {row.day for row in rows}


async def freshness(conn: AsyncConnection, tenant_id: UUID, f: Filters, now: datetime) -> Freshness:
    beats = (
        await conn.execute(
            select(consumer_heartbeats.c.consumer, consumer_heartbeats.c.last_seen_at).where(
                consumer_heartbeats.c.consumer.in_(list(CONSUMERS.values()))
            )
        )
    ).all()
    seen = [row.last_seen_at for row in beats]
    last_received = (
        await conn.execute(
            select(func.max(telemetry_sources.c.last_received_at)).where(
                telemetry_sources.c.tenant_id == tenant_id
            )
        )
    ).scalar_one()
    skipped = await pending_skipped_days(conn, tenant_id, f.from_at, f.until_at)
    return Freshness(
        as_of=now,
        consumer_last_seen_at=min(seen) if len(seen) == len(CONSUMERS) else None,
        last_received_at=last_received,
        partial=bool(skipped),
        skipped_days_pending=len(skipped),
    )


async def _telemetry_rows(conn: AsyncConnection, tenant_id: UUID) -> dict[str, Row[Any]]:
    rows = await conn.execute(
        select(telemetry_sources).where(telemetry_sources.c.tenant_id == tenant_id)
    )
    return {row.source: row for row in rows}


async def source_telemetry(
    conn: AsyncConnection, tenant_id: UUID, f: Filters, run_count: int
) -> list[SourceTelemetry]:
    known = await _telemetry_rows(conn, tenant_id)
    usage_by_source: dict[str, int] = dict(
        (
            await conn.execute(
                select(usage_records.c.source_kind, func.count())
                .where(*usage_where(tenant_id, f))
                .group_by(usage_records.c.source_kind)
            )
        ).all()
    )
    sessions_by_source: dict[str, int] = dict(
        (
            await conn.execute(
                select(sessions.c.source, func.count())
                .where(*session_where(tenant_id, f))
                .group_by(sessions.c.source)
            )
        ).all()
    )
    result: list[SourceTelemetry] = []
    for source in SOURCES if f.source is None else (f.source,):
        row = known.get(source)
        activity = usage_by_source.get(source, 0) + sessions_by_source.get(source, 0)
        if source == "native":
            activity += run_count
        first = row.first_event_at if row else None
        result.append(
            SourceTelemetry(
                source=source,
                state=telemetry_state(first, activity, f.until_at),
                first_event_at=first,
                last_event_at=row.last_event_at if row else None,
                last_received_at=row.last_received_at if row else None,
                records_in_window=activity,
            )
        )
    return result


async def overview(conn: AsyncConnection, tenant_id: UUID, f: Filters, now: datetime) -> Overview:
    metrics = await run_metrics(conn, tenant_id, f)
    return Overview(
        runs=metrics,
        usage=await usage_totals(conn, usage_where(tenant_id, f)),
        sessions=await session_totals(conn, tenant_id, f),
        sources=await source_telemetry(conn, tenant_id, f, metrics.runs),
        freshness=await freshness(conn, tenant_id, f, now),
    )


# --- trends ------------------------------------------------------------------------------


def _bucket(column: Any, interval: Interval) -> Any:
    unit = {"hour": "'hour'", "day": "'day'"}[interval]
    return func.date_trunc(literal_column(unit), func.timezone(literal_column("'UTC'"), column))


async def trends(
    conn: AsyncConnection, tenant_id: UUID, f: Filters, interval: Interval
) -> list[TrendBucket]:
    starts = bucket_starts(f.from_at, f.until_at, interval)
    run_bucket = _bucket(runs.c.started_at, interval).label("bucket")
    usage_bucket = _bucket(usage_records.c.occurred_at, interval).label("bucket")
    session_bucket = _bucket(sessions.c.started_at, interval).label("bucket")
    run_rows = {
        row.bucket: _run_metrics(row)
        for row in await conn.execute(
            select(run_bucket, *_run_columns()).where(*run_where(tenant_id, f)).group_by(run_bucket)
        )
    }
    usage_rows = {
        row.bucket: _usage_totals(row)
        for row in await conn.execute(
            select(usage_bucket, *_usage_columns())
            .where(*usage_where(tenant_id, f))
            .group_by(usage_bucket)
        )
    }
    session_rows = {
        row.bucket: _session_totals(row)
        for row in await conn.execute(
            select(session_bucket, *_session_columns())
            .where(*session_where(tenant_id, f))
            .group_by(session_bucket)
        )
    }
    known = await _telemetry_rows(conn, tenant_id)
    relevant = [row.first_event_at for name, row in known.items() if f.source in (None, name)]
    first = min(relevant) if relevant else None
    skipped = await pending_skipped_days(conn, tenant_id, f.from_at, f.until_at)
    step = timedelta(hours=1) if interval == "hour" else timedelta(days=1)
    buckets: list[TrendBucket] = []
    for start in starts:
        key = start.replace(tzinfo=None)
        lower, upper = max(start, f.from_at), min(start + step, f.until_at)
        buckets.append(
            TrendBucket(
                start=lower,
                end=upper,
                state=bucket_state(lower, upper, first, skipped),
                runs=run_rows.get(key, RunMetrics()),
                usage=usage_rows.get(key, UsageTotals()),
                sessions=session_rows.get(key, SessionTotals()),
            )
        )
    return buckets


# --- breakdowns --------------------------------------------------------------------------


async def breakdown(
    conn: AsyncConnection, tenant_id: UUID, f: Filters, dimension: Dimension
) -> list[BreakdownItem]:
    usage_key = {
        "agent": usage_records.c.agent_id,
        "source": usage_records.c.source_kind,
        "provider": usage_records.c.provider,
        "model": usage_records.c.model,
    }.get(dimension)
    run_key = {"agent": runs.c.agent_id, "status": runs.c.status}.get(dimension)
    usage_items: dict[str, UsageTotals] = {}
    if usage_key is not None:
        key = usage_key.label("key")
        for row in await conn.execute(
            select(key, *_usage_columns()).where(*usage_where(tenant_id, f)).group_by(key)
        ):
            usage_items[UNATTRIBUTED if row.key is None else str(row.key)] = _usage_totals(row)
    run_items: dict[str, RunMetrics] = {}
    if run_key is not None:
        key = run_key.label("key")
        for row in await conn.execute(
            select(key, *_run_columns()).where(*run_where(tenant_id, f)).group_by(key)
        ):
            run_items[str(row.key)] = _run_metrics(row)
    elif dimension == "source":
        metrics = await run_metrics(conn, tenant_id, f)
        if metrics.runs:
            run_items["native"] = metrics
    keys = sorted(set(usage_items) | set(run_items))
    return [
        BreakdownItem(
            key=key,
            usage=usage_items.get(key, UsageTotals()) if usage_key is not None else None,
            runs=run_items.get(key, RunMetrics())
            if run_key is not None or dimension == "source"
            else None,
        )
        for key in keys
    ]


# --- lists and details -------------------------------------------------------------------


def _page(
    query: Select[Any],
    time_column: Any,
    id_column: Any,
    after: tuple[datetime, str] | None,
    limit: int,
) -> Select[Any]:
    if after is not None:
        query = query.where(
            tuple_(time_column, id_column) < tuple_(literal(after[0]), literal(after[1]))
        )
    return query.order_by(time_column.desc(), id_column.desc()).limit(limit + 1)


async def list_runs(
    conn: AsyncConnection,
    tenant_id: UUID,
    f: Filters,
    after: tuple[datetime, str] | None,
    limit: int,
) -> list[Row[Any]]:
    query = select(runs).where(*run_where(tenant_id, f))
    return list(
        (await conn.execute(_page(query, runs.c.started_at, runs.c.run_id, after, limit))).all()
    )


async def list_sessions(
    conn: AsyncConnection,
    tenant_id: UUID,
    f: Filters,
    after: tuple[datetime, str] | None,
    limit: int,
) -> list[Row[Any]]:
    query = select(sessions).where(*session_where(tenant_id, f))
    return list(
        (
            await conn.execute(
                _page(query, sessions.c.started_at, sessions.c.session_id, after, limit)
            )
        ).all()
    )


async def list_usage(
    conn: AsyncConnection,
    tenant_id: UUID,
    f: Filters,
    after: tuple[datetime, str] | None,
    limit: int,
) -> list[Row[Any]]:
    query = select(usage_records).where(*usage_where(tenant_id, f))
    return list(
        (
            await conn.execute(
                _page(query, usage_records.c.occurred_at, usage_records.c.usage_id, after, limit)
            )
        ).all()
    )


async def get_run(conn: AsyncConnection, tenant_id: UUID, run_id: str) -> Row[Any] | None:
    return (
        await conn.execute(
            select(runs).where(runs.c.tenant_id == tenant_id, runs.c.run_id == run_id)
        )
    ).first()


async def get_session(conn: AsyncConnection, tenant_id: UUID, session_id: str) -> Row[Any] | None:
    return (
        await conn.execute(
            select(sessions).where(
                sessions.c.tenant_id == tenant_id, sessions.c.session_id == session_id
            )
        )
    ).first()


async def received_usage_ids(
    conn: AsyncConnection, tenant_id: UUID, usage_ids: Sequence[str]
) -> set[str]:
    if not usage_ids:
        return set()
    rows = await conn.execute(
        select(usage_records.c.usage_id).where(
            usage_records.c.tenant_id == tenant_id, usage_records.c.usage_id.in_(list(usage_ids))
        )
    )
    return set(rows.scalars())


def linked_usage(
    tenant_id: UUID, *, run_id: str | None = None, session_id: str | None = None
) -> list[ColumnElement[bool]]:
    where: list[ColumnElement[bool]] = [usage_records.c.tenant_id == tenant_id]
    if run_id is not None:
        where.append(usage_records.c.run_id == run_id)
    if session_id is not None:
        where.append(usage_records.c.session_id == session_id)
    return where


async def skipped(
    conn: AsyncConnection, tenant_id: UUID, from_at: datetime, until_at: datetime
) -> list[Row[Any]]:
    rows = await conn.execute(
        select(skipped_periods)
        .where(
            skipped_periods.c.tenant_id == tenant_id,
            and_(
                skipped_periods.c.day >= from_at.astimezone(UTC).date(),
                skipped_periods.c.day
                <= (until_at - timedelta(microseconds=1)).astimezone(UTC).date(),
            ),
        )
        .order_by(skipped_periods.c.day, skipped_periods.c.stream, skipped_periods.c.reason)
    )
    return list(rows.all())


async def recent_backfills(
    conn: AsyncConnection, tenant_id: UUID, limit: int = 20
) -> list[Row[Any]]:
    rows = await conn.execute(
        select(backfills)
        .where(backfills.c.tenant_id == tenant_id)
        .order_by(backfills.c.created_at.desc(), backfills.c.id.desc())
        .limit(limit)
    )
    return list(rows.all())
