"""Public Observability API. Every route is role-gated and licensed per tenant (module.yaml)."""

import json
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Annotated, Any, Literal
from uuid import UUID

from agentos_auth import Principal
from agentos_service_kit import ApiError
from fastapi import APIRouter, Depends, Path, Query, Request, Response
from pydantic import AwareDatetime
from sqlalchemy import Row

from agentos_observability.adapters.cursor import InvalidCursorError
from agentos_observability.api.container import Container
from agentos_observability.api.schemas import (
    BackfillIn,
    BackfillList,
    BackfillOut,
    BreakdownItemOut,
    BreakdownOut,
    CoverageOut,
    Dimension,
    ErrorEnvelope,
    FreshnessOut,
    Interval,
    OverviewOut,
    RecordTokens,
    RunDetail,
    RunMetricsOut,
    RunOut,
    RunPage,
    RunStatus,
    SessionDetail,
    SessionOut,
    SessionPage,
    SessionTotalsOut,
    SkippedDayOut,
    SourceKind,
    SourceTelemetryOut,
    TokenTotals,
    TrendBucketOut,
    TrendsOut,
    UsagePage,
    UsageRecordOut,
    UsageTotalsOut,
    Window,
)
from agentos_observability.application import backfill, queries
from agentos_observability.domain.metrics import MAX_BUCKETS

_ERRORS: dict[int | str, dict[str, Any]] = {
    status: {"model": ErrorEnvelope, "description": description}
    for status, description in {
        401: "Not signed in or the session expired.",
        403: "Forbidden (role) or module_not_licensed for this workspace.",
        404: "Not found in this workspace.",
        422: "Invalid request.",
        503: "A required dependency (for example licensing) is unavailable.",
    }.items()
}

router = APIRouter(prefix="/api/v1/observability", tags=["observability"], responses=_ERRORS)

DEFAULT_WINDOW = timedelta(days=30)
DRILLDOWN_PARAMS = {
    "agent": "agent_id",
    "source": "source",
    "provider": "provider",
    "model": "model",
    "status": "status",
}


def get_container(request: Request) -> Container:
    container: Container = request.app.state.container
    return container


def requires(action: str) -> Callable[[Request], Awaitable[Principal]]:
    async def dependency(request: Request) -> Principal:
        return await get_container(request).auth.require(action)(request)

    return dependency


def tenant_of(principal: Principal) -> UUID:
    if principal.tenant_id is None:
        raise ApiError(403, "forbidden", "Select a workspace first.")
    return principal.tenant_id


def _invalid(field: str, issue: str) -> ApiError:
    return ApiError(
        422, "validation_failed", "The request is invalid.", [{"field": field, "issue": issue}]
    )


def resolve_window(
    from_at: datetime | None, until_at: datetime | None, now: datetime, max_days: int
) -> tuple[datetime, datetime]:
    """Both bounds or neither; the default is the 30 days before now. [from, until)."""
    if from_at is None and until_at is None:
        return now - DEFAULT_WINDOW, now
    if from_at is None or until_at is None:
        raise _invalid("from", "from and until must be given together")
    if from_at >= until_at:
        raise _invalid("until", "until must be after from")
    if until_at - from_at > timedelta(days=max_days):
        raise _invalid("until", f"the window may span at most {max_days} days")
    return from_at, until_at


ContainerDep = Annotated[Container, Depends(get_container)]
Reader = Annotated[Principal, Depends(requires("observability.read"))]
Backfiller = Annotated[Principal, Depends(requires("observability.backfill.run"))]
Limit = Annotated[int, Query(ge=1, le=200)]
Cursor = Annotated[str | None, Query(max_length=2000)]


async def filters(
    container: ContainerDep,
    from_: Annotated[AwareDatetime | None, Query(alias="from")] = None,
    until: AwareDatetime | None = None,
    agent_id: UUID | None = None,
    source: SourceKind | None = None,
    provider: Annotated[str | None, Query(min_length=1, max_length=100)] = None,
    model: Annotated[str | None, Query(min_length=1, max_length=200)] = None,
    status: RunStatus | None = None,
) -> queries.Filters:
    start, end = resolve_window(from_, until, container.clock(), container.max_window_days)
    return queries.Filters(
        from_at=start,
        until_at=end,
        agent_id=agent_id,
        source=source,
        provider=provider,
        model=model,
        status=status,
    )


FiltersDep = Annotated[queries.Filters, Depends(filters)]


# --- mapping -----------------------------------------------------------------------------


def _window(f: queries.Filters) -> Window:
    return Window.model_validate({"from": f.from_at, "until": f.until_at})


def _query(f: queries.Filters, **overrides: str) -> dict[str, str]:
    params = {key: value for key, value in f.fingerprint().items() if value is not None}
    params.update(overrides)
    return params


def _runs(m: queries.RunMetrics) -> RunMetricsOut:
    rate = m.success_rate
    return RunMetricsOut(
        runs=m.runs,
        succeeded=m.succeeded,
        failed=m.failed,
        cancelled=m.cancelled,
        timed_out=m.timed_out,
        success_rate=None if rate is None else str(rate),
        success_rate_denominator=m.success_denominator,
        p95_latency_ms=m.p95_latency_ms,
        latency_samples=m.runs,
    )


def _usage(u: queries.UsageTotals) -> UsageTotalsOut:
    return UsageTotalsOut(
        records=u.records,
        simulated_records=u.simulated_records,
        incomplete_records=u.incomplete_records,
        tokens=TokenTotals(**u.tokens),
    )


def _sessions(s: queries.SessionTotals) -> SessionTotalsOut:
    return SessionTotalsOut(sessions=s.sessions, messages=s.messages)


def _freshness(f: queries.Freshness) -> FreshnessOut:
    return FreshnessOut(
        as_of=f.as_of,
        consumer_last_seen_at=f.consumer_last_seen_at,
        last_received_at=f.last_received_at,
        partial=f.partial,
        skipped_days_pending=f.skipped_days_pending,
    )


def _sources(items: Sequence[queries.SourceTelemetry]) -> list[SourceTelemetryOut]:
    return [
        SourceTelemetryOut.model_validate(
            {
                "source": item.source,
                "state": item.state,
                "first_event_at": item.first_event_at,
                "last_event_at": item.last_event_at,
                "last_received_at": item.last_received_at,
                "records_in_window": item.records_in_window,
            }
        )
        for item in items
    ]


def _run_out(row: Row[Any]) -> dict[str, Any]:
    return {
        "run_id": row.run_id,
        "agent_id": row.agent_id,
        "agent_version": row.agent_version,
        "status": row.status,
        "mode": row.mode,
        "started_at": row.started_at,
        "finished_at": row.finished_at,
        "duration_ms": row.duration_ms,
        "tool_call_count": row.tool_call_count,
        "error_code": row.error_code,
        "usage_records_declared": len(row.usage_ids),
    }


def _session_out(row: Row[Any]) -> dict[str, Any]:
    return {
        "session_id": row.session_id,
        "source": row.source,
        "revision": row.revision,
        "project_label": row.project_label,
        "started_at": row.started_at,
        "ended_at": row.ended_at,
        "duration_ms": row.duration_ms,
        "message_count": row.message_count,
        "usage_record_count": row.usage_record_count,
        "models": list(row.models),
    }


def _usage_record(row: Row[Any]) -> UsageRecordOut:
    return UsageRecordOut(
        usage_id=row.usage_id,
        occurred_at=row.occurred_at,
        source=row.source_kind,
        producer=row.producer,
        provider=row.provider,
        model=row.model,
        agent_id=row.agent_id,
        agent_version=row.agent_version,
        run_id=row.run_id,
        session_id=row.session_id,
        simulated=row.simulated,
        tokens=RecordTokens(
            input_uncached=row.input_uncached,
            cache_read=row.cache_read,
            cache_write=row.cache_write,
            output=row.output,
            reasoning=row.reasoning,
        ),
        missing_categories=list(row.missing_categories),
        telemetry="incomplete" if row.incomplete else "complete",
        pricing_status=row.pricing_status,
        ingested_via=row.ingested_via,
    )


def _backfill_out(row: Row[Any]) -> BackfillOut:
    return BackfillOut(
        id=row.id,
        status=row.status,
        window=Window.model_validate({"from": row.from_at, "until": row.until_at}),
        mode=row.mode,
        requested_by=row.requested_by,
        inserted=row.inserted,
        duplicates=row.duplicates,
        rejected=row.rejected,
        error_code=row.error_code,
        sources=list(row.sources),
        created_at=row.created_at,
        started_at=row.started_at,
        finished_at=row.finished_at,
    )


# --- pagination --------------------------------------------------------------------------


def _scope(name: str, f: queries.Filters) -> str:
    return f"{name}:{json.dumps(f.fingerprint(), sort_keys=True)}"


def _after(
    container: Container, tenant_id: UUID, scope: str, cursor: str | None
) -> tuple[datetime, str] | None:
    if cursor is None:
        return None
    try:
        position = container.cursors.decode(cursor, tenant_id, scope)
        return datetime.fromisoformat(position["t"]), str(position["id"])
    except (InvalidCursorError, KeyError, ValueError, TypeError) as exc:
        raise ApiError(400, "bad_request", "The cursor is invalid for this query.") from exc


def _next(
    container: Container,
    tenant_id: UUID,
    scope: str,
    rows: list[Row[Any]],
    limit: int,
    time_field: str,
    id_field: str,
) -> tuple[list[Row[Any]], str | None]:
    if len(rows) <= limit:
        return rows, None
    rows = rows[:limit]
    last = rows[-1]._mapping
    token = container.cursors.encode(
        tenant_id, scope, {"t": last[time_field].isoformat(), "id": last[id_field]}
    )
    return rows, token


# --- aggregates --------------------------------------------------------------------------


@router.get("/overview", response_model=OverviewOut)
async def get_overview(principal: Reader, container: ContainerDep, f: FiltersDep) -> OverviewOut:
    tenant_id = tenant_of(principal)
    async with container.engine.connect() as conn:
        result = await queries.overview(conn, tenant_id, f, container.clock())
    return OverviewOut(
        window=_window(f),
        runs=_runs(result.runs),
        usage=_usage(result.usage),
        sessions=_sessions(result.sessions),
        sources=_sources(result.sources),
        freshness=_freshness(result.freshness),
    )


@router.get("/trends", response_model=TrendsOut)
async def get_trends(
    principal: Reader, container: ContainerDep, f: FiltersDep, interval: Interval = "day"
) -> TrendsOut:
    tenant_id = tenant_of(principal)
    span = f.until_at - f.from_at
    if span / (timedelta(hours=1) if interval == "hour" else timedelta(days=1)) > MAX_BUCKETS:
        raise _invalid("interval", f"at most {MAX_BUCKETS} buckets; use a coarser interval")
    now = container.clock()
    async with container.engine.connect() as conn:
        buckets = await queries.trends(conn, tenant_id, f, interval)
        fresh = await queries.freshness(conn, tenant_id, f, now)
    return TrendsOut(
        window=_window(f),
        interval=interval,
        buckets=[
            TrendBucketOut(
                start=bucket.start,
                end=bucket.end,
                state=bucket.state,
                runs=_runs(bucket.runs),
                usage=_usage(bucket.usage),
                sessions=_sessions(bucket.sessions),
                drilldown=_query(
                    f, **{"from": bucket.start.isoformat(), "until": bucket.end.isoformat()}
                ),
            )
            for bucket in buckets
        ],
        freshness=_freshness(fresh),
    )


@router.get("/breakdown", response_model=BreakdownOut)
async def get_breakdown(
    principal: Reader, container: ContainerDep, f: FiltersDep, dimension: Dimension
) -> BreakdownOut:
    tenant_id = tenant_of(principal)
    async with container.engine.connect() as conn:
        items = await queries.breakdown(conn, tenant_id, f, dimension)
        fresh = await queries.freshness(conn, tenant_id, f, container.clock())
    param = DRILLDOWN_PARAMS[dimension]
    return BreakdownOut(
        window=_window(f),
        dimension=dimension,
        items=[
            BreakdownItemOut(
                key=item.key,
                usage=None if item.usage is None else _usage(item.usage),
                runs=None if item.runs is None else _runs(item.runs),
                drilldown=None
                if item.key == queries.UNATTRIBUTED
                else _query(f, **{param: item.key}),
            )
            for item in items
        ],
        freshness=_freshness(fresh),
    )


@router.get("/coverage", response_model=CoverageOut)
async def get_coverage(principal: Reader, container: ContainerDep, f: FiltersDep) -> CoverageOut:
    tenant_id = tenant_of(principal)
    async with container.engine.connect() as conn:
        result = await queries.overview(conn, tenant_id, f, container.clock())
        skipped = await queries.skipped(conn, tenant_id, f.from_at, f.until_at)
        jobs = await backfill.list_backfills(conn, tenant_id, 20)
    return CoverageOut(
        window=_window(f),
        sources=_sources(result.sources),
        skipped=[
            SkippedDayOut(
                stream=row.stream,
                day=row.day,
                reason=row.reason,
                events=row.events,
                recovered_at=row.recovered_at,
                recovered_by=row.recovered_by,
            )
            for row in skipped
        ],
        backfills=[_backfill_out(row) for row in jobs],
        freshness=_freshness(result.freshness),
    )


# --- runs, sessions and usage records ----------------------------------------------------


@router.get("/runs", response_model=RunPage)
async def list_runs(
    principal: Reader,
    container: ContainerDep,
    f: FiltersDep,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> RunPage:
    tenant_id = tenant_of(principal)
    scope = _scope("runs", f)
    after = _after(container, tenant_id, scope, cursor)
    async with container.engine.connect() as conn:
        rows = await queries.list_runs(conn, tenant_id, f, after, limit)
    rows, token = _next(container, tenant_id, scope, rows, limit, "started_at", "run_id")
    return RunPage(items=[RunOut.model_validate(_run_out(row)) for row in rows], next_cursor=token)


@router.get("/runs/{run_id}", response_model=RunDetail)
async def get_run(
    principal: Reader,
    container: ContainerDep,
    run_id: Annotated[str, Path(max_length=300)],
) -> RunDetail:
    tenant_id = tenant_of(principal)
    async with container.engine.connect() as conn:
        row = await queries.get_run(conn, tenant_id, run_id)
        if row is None:
            raise ApiError(404, "not_found", "Run not found.")
        totals = await queries.usage_totals(conn, queries.linked_usage(tenant_id, run_id=run_id))
        received = await queries.received_usage_ids(conn, tenant_id, list(row.usage_ids))
    missing = [usage_id for usage_id in row.usage_ids if usage_id not in received]
    return RunDetail.model_validate(
        {
            **_run_out(row),
            "usage": _usage(totals),
            "usage_ids": list(row.usage_ids),
            "missing_usage_ids": missing,
            "telemetry": "incomplete" if missing or totals.incomplete_records else "complete",
        }
    )


@router.get("/sessions", response_model=SessionPage)
async def list_sessions(
    principal: Reader,
    container: ContainerDep,
    f: FiltersDep,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> SessionPage:
    tenant_id = tenant_of(principal)
    scope = _scope("sessions", f)
    after = _after(container, tenant_id, scope, cursor)
    async with container.engine.connect() as conn:
        rows = await queries.list_sessions(conn, tenant_id, f, after, limit)
    rows, token = _next(container, tenant_id, scope, rows, limit, "started_at", "session_id")
    return SessionPage(
        items=[SessionOut.model_validate(_session_out(row)) for row in rows], next_cursor=token
    )


@router.get("/sessions/{session_id}", response_model=SessionDetail)
async def get_session(
    principal: Reader, container: ContainerDep, session_id: Annotated[str, Path(max_length=300)]
) -> SessionDetail:
    tenant_id = tenant_of(principal)
    async with container.engine.connect() as conn:
        row = await queries.get_session(conn, tenant_id, session_id)
        if row is None:
            raise ApiError(404, "not_found", "Session not found.")
        totals = await queries.usage_totals(
            conn, queries.linked_usage(tenant_id, session_id=session_id)
        )
    return SessionDetail.model_validate(
        {
            **_session_out(row),
            "usage": _usage(totals),
            "telemetry": (
                "incomplete"
                if totals.records < row.usage_record_count or totals.incomplete_records
                else "complete"
            ),
        }
    )


@router.get("/usage-records", response_model=UsagePage)
async def list_usage_records(
    principal: Reader,
    container: ContainerDep,
    f: FiltersDep,
    run_id: Annotated[str | None, Query(min_length=1, max_length=300)] = None,
    session_id: Annotated[str | None, Query(min_length=1, max_length=300)] = None,
    telemetry: Annotated[
        Literal["complete", "incomplete"] | None,
        Query(description="incomplete: records missing a billable token category"),
    ] = None,
    limit: Limit = 50,
    cursor: Cursor = None,
) -> UsagePage:
    tenant_id = tenant_of(principal)
    f = replace(f, run_id=run_id, session_id=session_id, telemetry=telemetry)
    scope = _scope("usage", f)
    after = _after(container, tenant_id, scope, cursor)
    async with container.engine.connect() as conn:
        rows = await queries.list_usage(conn, tenant_id, f, after, limit)
    rows, token = _next(container, tenant_id, scope, rows, limit, "occurred_at", "usage_id")
    return UsagePage(items=[_usage_record(row) for row in rows], next_cursor=token)


# --- backfill ----------------------------------------------------------------------------


@router.post("/backfills", response_model=BackfillOut, status_code=201)
async def request_backfill(
    principal: Backfiller, container: ContainerDep, body: BackfillIn, response: Response
) -> BackfillOut:
    tenant_id = tenant_of(principal)
    now = container.clock()
    from_at, until_at = resolve_window(body.from_, body.until, now, container.max_window_days)
    if until_at > now:
        raise _invalid("until", "until must not be in the future")
    try:
        async with container.engine.begin() as conn:
            row = await backfill.request_backfill(
                conn,
                tenant_id=tenant_id,
                actor=principal.user_id,
                from_at=from_at,
                until_at=until_at,
                mode=body.mode,
                now=now,
            )
    except backfill.BackfillConflictError as exc:
        raise ApiError(409, "conflict", "A backfill is already queued or running.") from exc
    response.headers["Location"] = f"/api/v1/observability/backfills/{row.id}"
    return _backfill_out(row)


@router.get("/backfills", response_model=BackfillList)
async def list_backfills(
    principal: Reader, container: ContainerDep, limit: Limit = 50
) -> BackfillList:
    tenant_id = tenant_of(principal)
    async with container.engine.connect() as conn:
        rows = await backfill.list_backfills(conn, tenant_id, limit)
    return BackfillList(items=[_backfill_out(row) for row in rows])


@router.get("/backfills/{backfill_id}", response_model=BackfillOut)
async def get_backfill(
    principal: Reader, container: ContainerDep, backfill_id: UUID
) -> BackfillOut:
    tenant_id = tenant_of(principal)
    async with container.engine.connect() as conn:
        row = await backfill.get_backfill(conn, tenant_id, backfill_id)
    if row is None:
        raise ApiError(404, "not_found", "Backfill not found.")
    return _backfill_out(row)
