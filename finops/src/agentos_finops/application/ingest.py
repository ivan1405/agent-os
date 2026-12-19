"""Live event handlers. Unlicensed tenants are skipped (and recorded) so the shared consumer
never blocks; licensing outages are retried by the broker and recorded when they persist."""

import logging
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Literal
from uuid import UUID

from agentos_messaging import EventEnvelope, durable_name
from agentos_messaging.outbox import claim
from pydantic import AwareDatetime, BaseModel, ConfigDict, ValidationError
from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_finops.adapters.licensing import LicenseGate, LicensingUnavailableError
from agentos_finops.adapters.tables import backfills, dead_letters, event_inbox, license_states
from agentos_finops.application.budgets import evaluate_budgets
from agentos_finops.application.costlines import reattribute_usage, record_skip, store_usage
from agentos_finops.domain.budgets import month_of
from agentos_finops.domain.usage import (
    USAGE_PRODUCERS,
    UsageAttributedV1,
    UsageFact,
    UsageRecordedV1,
)
from agentos_finops.settings import MODULE_ID

USAGE_REF = "usage.recorded.v1"
LICENSE_REF = "license.changed.v1"
ATTRIBUTION_REF = "usage.attributed.v1"
USAGE_CONSUMER = durable_name(MODULE_ID, USAGE_REF)
ATTRIBUTION_CONSUMER = durable_name(MODULE_ID, ATTRIBUTION_REF)
LICENSE_CONSUMER = durable_name(MODULE_ID, LICENSE_REF)
ENTITLEMENT = MODULE_ID

Outcome = Literal[
    "stored", "duplicate_usage", "duplicate_event", "skipped", "rejected", "ignored", "applied"
]
Clock = Callable[[], datetime]
_log = logging.getLogger("agentos.finops.ingest")


def utc_now() -> datetime:
    return datetime.now(UTC)


class LicenseChangedV1(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)

    grant_id: UUID
    entitlement: str
    status: Literal["active", "suspended", "revoked", "expired"]
    valid_from: AwareDatetime | None = None
    valid_until: AwareDatetime | None = None
    changed_by: str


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


class UsageConsumer:
    def __init__(self, engine: AsyncEngine, gate: LicenseGate, clock: Clock = utc_now) -> None:
        self._engine = engine
        self._gate = gate
        self._clock = clock

    async def handle(self, envelope: EventEnvelope) -> Outcome:
        if envelope.ref != USAGE_REF:
            await _dead_letter(self._engine, envelope, USAGE_CONSUMER, "unexpected_event_type")
            return "rejected"
        if envelope.producer not in USAGE_PRODUCERS:
            await _dead_letter(self._engine, envelope, USAGE_CONSUMER, "unexpected_producer")
            return "rejected"
        try:
            payload = UsageRecordedV1.model_validate(envelope.data)
        except ValidationError:
            await _dead_letter(self._engine, envelope, USAGE_CONSUMER, "invalid_payload")
            return "rejected"
        fact = UsageFact.from_payload(envelope.tenant_id, envelope.producer, payload)
        status = await self._gate.status(envelope.tenant_id)
        now = self._clock()
        async with self._engine.begin() as conn:
            if not await claim(conn, event_inbox, envelope, USAGE_CONSUMER):
                return "duplicate_event"
            if status != "active":
                await record_skip(conn, envelope.tenant_id, fact.occurred_at, status, now)
                return "skipped"
            if not await store_usage(conn, fact, "live", now):
                return "duplicate_usage"
            await evaluate_budgets(conn, envelope.tenant_id, month_of(fact.occurred_at), now)
        return "stored"

    async def on_dead_letter(self, envelope: EventEnvelope, exc: BaseException) -> None:
        """After the broker gave up: a persistent licensing outage becomes a skipped period."""
        if not isinstance(exc, LicensingUnavailableError):
            await _dead_letter(self._engine, envelope, USAGE_CONSUMER, "handler_failed")
            return
        try:
            occurred_at = UsageRecordedV1.model_validate(envelope.data).occurred_at
        except ValidationError:
            occurred_at = envelope.occurred_at
        async with self._engine.begin() as conn:
            if await claim(conn, event_inbox, envelope, USAGE_CONSUMER):
                await record_skip(
                    conn, envelope.tenant_id, occurred_at, "licensing_unavailable", self._clock()
                )


class AttributionConsumer:
    """Moves stored imported usage to the agent its sessions now belong to. Usage stored later
    already carries that agent; an unlicensed tenant has nothing stored to move."""

    def __init__(self, engine: AsyncEngine, gate: LicenseGate, clock: Clock = utc_now) -> None:
        self._engine = engine
        self._gate = gate
        self._clock = clock

    async def handle(self, envelope: EventEnvelope) -> Outcome:
        if envelope.ref != ATTRIBUTION_REF:
            await _dead_letter(
                self._engine, envelope, ATTRIBUTION_CONSUMER, "unexpected_event_type"
            )
            return "rejected"
        if envelope.producer != "ingestion":
            await _dead_letter(self._engine, envelope, ATTRIBUTION_CONSUMER, "unexpected_producer")
            return "rejected"
        try:
            payload = UsageAttributedV1.model_validate(envelope.data)
        except ValidationError:
            await _dead_letter(self._engine, envelope, ATTRIBUTION_CONSUMER, "invalid_payload")
            return "rejected"
        status = await self._gate.status(envelope.tenant_id)
        now = self._clock()
        async with self._engine.begin() as conn:
            if not await claim(conn, event_inbox, envelope, ATTRIBUTION_CONSUMER):
                return "duplicate_event"
            if status != "active":
                return "skipped"
            months = await reattribute_usage(
                conn, envelope.tenant_id, payload.source, payload.session_ids, payload.agent_id
            )
            for month in sorted(months):
                await evaluate_budgets(conn, envelope.tenant_id, month, now)
        return "applied" if months else "ignored"

    async def on_dead_letter(self, envelope: EventEnvelope, exc: BaseException) -> None:
        await _dead_letter(self._engine, envelope, ATTRIBUTION_CONSUMER, "handler_failed")


class LicenseConsumer:
    """Tracks the last known grant for display and stops queued work on loss of license.
    Access decisions still ask licensing every time."""

    def __init__(self, engine: AsyncEngine, clock: Clock = utc_now) -> None:
        self._engine = engine
        self._clock = clock

    async def handle(self, envelope: EventEnvelope) -> Outcome:
        try:
            data = LicenseChangedV1.model_validate(envelope.data)
        except ValidationError:
            await _dead_letter(self._engine, envelope, LICENSE_CONSUMER, "invalid_payload")
            return "rejected"
        async with self._engine.begin() as conn:
            if not await claim(conn, event_inbox, envelope, LICENSE_CONSUMER):
                return "duplicate_event"
            if data.entitlement != ENTITLEMENT:
                return "ignored"
            statement = pg_insert(license_states).values(
                tenant_id=envelope.tenant_id,
                status=data.status,
                grant_id=data.grant_id,
                valid_from=data.valid_from,
                valid_until=data.valid_until,
                changed_at=envelope.occurred_at,
                event_id=envelope.id,
            )
            await conn.execute(
                statement.on_conflict_do_update(
                    index_elements=["tenant_id"],
                    set_={
                        "status": statement.excluded.status,
                        "grant_id": statement.excluded.grant_id,
                        "valid_from": statement.excluded.valid_from,
                        "valid_until": statement.excluded.valid_until,
                        "changed_at": statement.excluded.changed_at,
                        "event_id": statement.excluded.event_id,
                    },
                    where=license_states.c.changed_at <= statement.excluded.changed_at,
                )
            )
            if data.status != "active":
                await conn.execute(
                    update(backfills)
                    .where(
                        backfills.c.tenant_id == envelope.tenant_id, backfills.c.status == "queued"
                    )
                    .values(
                        status="cancelled",
                        error_code="module_not_licensed",
                        finished_at=self._clock(),
                    )
                )
        return "applied"
