"""Event handlers that maintain this module's own projections of sessions, runs and usage.

Each event type has its own durable consumer. Unlicensed tenants are skipped and counted per
stream, UTC day and reason; the shared consumer never blocks. Licensing outages are retried by
the broker, then recorded as `licensing_unavailable`.
"""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from agentos_messaging import EventEnvelope, durable_name
from agentos_messaging.outbox import claim
from pydantic import BaseModel, ValidationError
from sqlalchemy import and_, func, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from agentos_observability.adapters.licensing import LicenseGate, LicensingUnavailableError
from agentos_observability.adapters.tables import (
    dead_letters,
    event_inbox,
    runs,
    sessions,
    skipped_periods,
    telemetry_sources,
    usage_records,
)
from agentos_observability.domain.events import (
    RunCompletedV1,
    SessionImportedV1,
    UsageAttributedV1,
    UsageRecordedV1,
    duration_ms,
)
from agentos_observability.settings import MODULE_ID

SESSION_REF = "session.imported.v1"
RUN_REF = "run.completed.v1"
USAGE_REF = "usage.recorded.v1"
ATTRIBUTION_REF = "usage.attributed.v1"
REFS = (SESSION_REF, RUN_REF, USAGE_REF, ATTRIBUTION_REF)
CONSUMERS = {ref: durable_name(MODULE_ID, ref) for ref in REFS}
STREAMS = {SESSION_REF: "sessions", RUN_REF: "runs", USAGE_REF: "usage"}
PRODUCERS = {
    SESSION_REF: frozenset({"ingestion"}),
    RUN_REF: frozenset({"runtime"}),
    USAGE_REF: frozenset({"runtime", "ingestion"}),
    ATTRIBUTION_REF: frozenset({"ingestion"}),
}
PAYLOADS: dict[str, type[BaseModel]] = {
    SESSION_REF: SessionImportedV1,
    RUN_REF: RunCompletedV1,
    USAGE_REF: UsageRecordedV1,
    ATTRIBUTION_REF: UsageAttributedV1,
}
ENTITLEMENT = MODULE_ID

Outcome = Literal[
    "stored",
    "stale_revision",
    "duplicate_record",
    "duplicate_event",
    "skipped",
    "rejected",
    "applied",
    "ignored",
]
Clock = Callable[[], datetime]
_log = logging.getLogger("agentos.observability.projections")


def utc_now() -> datetime:
    return datetime.now(UTC)


def occurred_at(payload: BaseModel) -> datetime:
    if isinstance(payload, UsageRecordedV1):
        return payload.occurred_at
    if isinstance(payload, (RunCompletedV1, SessionImportedV1)):
        return payload.started_at
    raise TypeError(type(payload).__name__)


async def record_skip(
    conn: AsyncConnection,
    tenant_id: UUID,
    stream: str,
    at: datetime,
    reason: str,
    now: datetime,
) -> None:
    statement = pg_insert(skipped_periods).values(
        tenant_id=tenant_id,
        stream=stream,
        day=at.astimezone(UTC).date(),
        reason=reason,
        events=1,
        first_occurred_at=at,
        last_occurred_at=at,
        first_skipped_at=now,
        last_skipped_at=now,
    )
    await conn.execute(
        statement.on_conflict_do_update(
            index_elements=["tenant_id", "stream", "day", "reason"],
            set_={
                "events": skipped_periods.c.events + 1,
                "first_occurred_at": func.least(
                    skipped_periods.c.first_occurred_at, statement.excluded.first_occurred_at
                ),
                "last_occurred_at": func.greatest(
                    skipped_periods.c.last_occurred_at, statement.excluded.last_occurred_at
                ),
                "last_skipped_at": statement.excluded.last_skipped_at,
                "recovered_by": None,
                "recovered_at": None,
            },
        )
    )


async def touch_telemetry(
    conn: AsyncConnection, tenant_id: UUID, source: str, at: datetime, now: datetime
) -> None:
    statement = pg_insert(telemetry_sources).values(
        tenant_id=tenant_id,
        source=source,
        first_event_at=at,
        last_event_at=at,
        last_received_at=now,
    )
    await conn.execute(
        statement.on_conflict_do_update(
            index_elements=["tenant_id", "source"],
            set_={
                "first_event_at": func.least(
                    telemetry_sources.c.first_event_at, statement.excluded.first_event_at
                ),
                "last_event_at": func.greatest(
                    telemetry_sources.c.last_event_at, statement.excluded.last_event_at
                ),
                "last_received_at": statement.excluded.last_received_at,
            },
        )
    )


# A later delivery of the same usage key replaces the stored record only when it reports a
# strict subset of the missing token categories (a more complete record of the same call).
UPGRADE_COLUMNS = (
    "input_uncached",
    "cache_read",
    "cache_write",
    "output",
    "reasoning",
    "missing_categories",
    "incomplete",
    "pricing_status",
)


async def store_usage(
    conn: AsyncConnection,
    tenant_id: UUID,
    producer: str,
    payload: UsageRecordedV1,
    via: str,
    now: datetime,
) -> bool:
    """Insert keyed by (tenant_id, usage_id): replays, reimports and backfills converge. True for
    a new record or a completeness upgrade; unreported categories stay null, never zero."""
    statement = pg_insert(usage_records).values(
        tenant_id=tenant_id,
        usage_id=payload.usage_id,
        occurred_at=payload.occurred_at,
        source_kind=payload.source.kind,
        producer=producer,
        provider=payload.provider,
        model=payload.model,
        agent_id=payload.source.agent_id,
        agent_version=payload.source.agent_version,
        run_id=payload.source.run_id,
        session_id=payload.source.session_id,
        simulated=payload.source.simulated,
        input_uncached=payload.reported("input_uncached"),
        cache_read=payload.reported("cache_read"),
        cache_write=payload.reported("cache_write"),
        output=payload.reported("output"),
        reasoning=payload.reported("reasoning"),
        missing_categories=list(payload.missing()),
        incomplete=payload.incomplete,
        pricing_status=payload.pricing.status,
        ingested_via=via,
        received_at=now,
    )
    excluded = statement.excluded
    statement = statement.on_conflict_do_update(
        index_elements=["tenant_id", "usage_id"],
        set_={name: excluded[name] for name in UPGRADE_COLUMNS},
        where=and_(
            usage_records.c.missing_categories.contains(excluded.missing_categories),
            func.cardinality(usage_records.c.missing_categories)
            > func.cardinality(excluded.missing_categories),
        ),
    )
    stored = (await conn.execute(statement.returning(usage_records.c.usage_id))).first()
    if stored is not None:
        await touch_telemetry(conn, tenant_id, payload.source.kind, payload.occurred_at, now)
    return stored is not None


async def reattribute_usage(
    conn: AsyncConnection, tenant_id: UUID, payload: UsageAttributedV1
) -> int:
    """Move stored imported usage of these sessions to the agent they now belong to."""
    result = await conn.execute(
        update(usage_records)
        .where(
            usage_records.c.tenant_id == tenant_id,
            usage_records.c.producer == "ingestion",
            usage_records.c.source_kind == payload.source,
            usage_records.c.session_id.in_(payload.session_ids),
            usage_records.c.agent_id.is_distinct_from(payload.agent_id),
        )
        .values(agent_id=payload.agent_id, agent_version=None)
    )
    return result.rowcount


async def _store_run(
    conn: AsyncConnection, envelope: EventEnvelope, payload: RunCompletedV1, now: datetime
) -> bool:
    inserted = (
        await conn.execute(
            pg_insert(runs)
            .values(
                tenant_id=envelope.tenant_id,
                run_id=payload.run_id,
                agent_id=payload.agent_id,
                agent_version=payload.agent_version,
                status=payload.status,
                mode=payload.mode,
                started_at=payload.started_at,
                finished_at=payload.finished_at,
                duration_ms=payload.duration_ms,
                tool_call_count=payload.tool_call_count,
                usage_ids=payload.usage_ids,
                error_code=payload.error_code,
                event_id=envelope.id,
                received_at=now,
            )
            .on_conflict_do_nothing(index_elements=["tenant_id", "run_id"])
            .returning(runs.c.run_id)
        )
    ).first()
    if inserted is not None:
        await touch_telemetry(conn, envelope.tenant_id, "native", payload.started_at, now)
    return inserted is not None


async def _store_session(
    conn: AsyncConnection, envelope: EventEnvelope, payload: SessionImportedV1, now: datetime
) -> bool:
    """Sessions are re-imported with increasing revisions; only a newer revision wins."""
    values = {
        "tenant_id": envelope.tenant_id,
        "session_id": payload.session_id,
        "source": payload.source,
        "revision": payload.revision,
        "project_label": payload.project_label,
        "started_at": payload.started_at,
        "ended_at": payload.ended_at,
        "duration_ms": (
            duration_ms(payload.started_at, payload.ended_at) if payload.ended_at else None
        ),
        "message_count": payload.message_count,
        "usage_record_count": payload.usage_record_count,
        "models": sorted(set(payload.models)),
        "event_id": envelope.id,
        "updated_at": now,
    }
    statement = pg_insert(sessions).values(**values)
    changed = (
        await conn.execute(
            statement.on_conflict_do_update(
                index_elements=["tenant_id", "session_id"],
                set_={
                    key: statement.excluded[key]
                    for key in values
                    if key not in ("tenant_id", "session_id")
                },
                where=sessions.c.revision < statement.excluded.revision,
            ).returning(sessions.c.session_id)
        )
    ).first()
    if changed is not None:
        await touch_telemetry(conn, envelope.tenant_id, payload.source, payload.started_at, now)
    return changed is not None


async def _dead_letter(
    engine: AsyncEngine, envelope: EventEnvelope, consumer: str, reason: str
) -> None:
    async with engine.begin() as conn:
        if not await claim(conn, event_inbox, envelope, consumer):
            return
        await conn.execute(
            pg_insert(dead_letters)
            .values(
                event_id=envelope.id,
                consumer=consumer,
                tenant_id=envelope.tenant_id,
                event_ref=envelope.ref,
                reason=reason,
            )
            .on_conflict_do_nothing()
        )
    _log.warning(
        "event rejected",
        extra={"fields": {"event_id": str(envelope.id), "event": envelope.ref, "reason": reason}},
    )


class Projector:
    def __init__(self, engine: AsyncEngine, gate: LicenseGate, clock: Clock = utc_now) -> None:
        self._engine = engine
        self._gate = gate
        self._clock = clock

    async def handle(self, envelope: EventEnvelope) -> Outcome:
        ref = envelope.ref
        if ref not in PAYLOADS:
            await _dead_letter(
                self._engine, envelope, durable_name(MODULE_ID, ref), "unexpected_event_type"
            )
            return "rejected"
        consumer = CONSUMERS[ref]
        if envelope.producer not in PRODUCERS[ref]:
            await _dead_letter(self._engine, envelope, consumer, "unexpected_producer")
            return "rejected"
        try:
            payload = PAYLOADS[ref].model_validate(envelope.data)
        except ValidationError:
            await _dead_letter(self._engine, envelope, consumer, "invalid_payload")
            return "rejected"
        status = await self._gate.status(envelope.tenant_id)
        now = self._clock()
        async with self._engine.begin() as conn:
            if not await claim(conn, event_inbox, envelope, consumer):
                return "duplicate_event"
            if status != "active":
                if isinstance(payload, UsageAttributedV1):
                    # Nothing stored to move; a later backfill exports the current agent.
                    return "skipped"
                await record_skip(
                    conn, envelope.tenant_id, STREAMS[ref], occurred_at(payload), status, now
                )
                return "skipped"
            if isinstance(payload, UsageAttributedV1):
                moved = await reattribute_usage(conn, envelope.tenant_id, payload)
                return "applied" if moved else "ignored"
            if isinstance(payload, UsageRecordedV1):
                stored = await store_usage(
                    conn, envelope.tenant_id, envelope.producer, payload, "live", now
                )
                return "stored" if stored else "duplicate_record"
            if isinstance(payload, RunCompletedV1):
                return (
                    "stored"
                    if await _store_run(conn, envelope, payload, now)
                    else "duplicate_record"
                )
            assert isinstance(payload, SessionImportedV1)
            return (
                "stored" if await _store_session(conn, envelope, payload, now) else "stale_revision"
            )

    async def on_dead_letter(self, envelope: EventEnvelope, exc: BaseException) -> None:
        ref = envelope.ref
        consumer = CONSUMERS.get(ref, durable_name(MODULE_ID, ref))
        if (
            not isinstance(exc, LicensingUnavailableError)
            or ref not in PAYLOADS
            or ref == ATTRIBUTION_REF
        ):
            await _dead_letter(self._engine, envelope, consumer, "handler_failed")
            return
        try:
            at = occurred_at(PAYLOADS[ref].model_validate(envelope.data))
        except ValidationError:
            at = envelope.occurred_at
        async with self._engine.begin() as conn:
            if await claim(conn, event_inbox, envelope, consumer):
                await record_skip(
                    conn,
                    envelope.tenant_id,
                    STREAMS[ref],
                    at,
                    "licensing_unavailable",
                    self._clock(),
                )
