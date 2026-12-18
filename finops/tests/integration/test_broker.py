"""End to end through a real NATS JetStream server: catch-up, dedupe, redelivery."""

import asyncio
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal

import nats
import pytest
from agentos_messaging import BrokerUser, EventEnvelope, JetStreamBroker, nats_config
from nats.js.api import StreamConfig
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_finops.adapters.licensing import EntitlementGate
from agentos_finops.adapters.tables import cost_lines, event_inbox, license_states, skipped_periods
from agentos_finops.application.ingest import (
    LICENSE_REF,
    USAGE_REF,
    LicenseConsumer,
    Outcome,
    UsageConsumer,
)
from tests.conftest import TENANT_A, TENANT_B, FakeLicensing, usage_event

pytestmark = pytest.mark.integration
USERS = [
    BrokerUser("runtime", "runtime-pw", publishes=[USAGE_REF]),
    BrokerUser("ingestion", "ingestion-pw", publishes=[USAGE_REF]),
    BrokerUser("licensing", "licensing-pw", publishes=[LICENSE_REF]),
    BrokerUser("finops", "finops-pw", consumes=[USAGE_REF, LICENSE_REF]),
]


async def _start(factory: Callable[[str], str]) -> str:
    url = factory(nats_config(USERS, "admin-pw"))
    admin = await nats.connect(url, user="admin", password="admin-pw")
    await admin.jetstream().add_stream(
        StreamConfig(name="EVENTS", subjects=["events.>"], duplicate_window=120)
    )
    await admin.close()
    return url


async def _connect(url: str, service_id: str) -> JetStreamBroker:
    return await JetStreamBroker.connect(
        url, service_id=service_id, user=service_id, password=f"{service_id}-pw"
    )


async def test_consumer_catches_up_dedupes_and_survives_a_failed_delivery(
    nats_server: Callable[[str], str],
    engine: AsyncEngine,
    gate: EntitlementGate,
    licensing: FakeLicensing,
    clock: list[datetime],
) -> None:
    url = await _start(nats_server)
    runtime = await _connect(url, "runtime")
    ingestion = await _connect(url, "ingestion")
    licensing.statuses[TENANT_A] = "active"
    live = usage_event()
    reimport = usage_event(producer="ingestion")
    unlicensed = usage_event(TENANT_B, usage_id="native:run-b:step-1")
    # Published before the consumer exists: the durable consumer must catch up.
    assert await runtime.publish(live) is True
    assert await runtime.publish(live) is False
    assert await ingestion.publish(reimport) is True
    assert await runtime.publish(unlicensed) is True

    usage = UsageConsumer(engine, gate, lambda: clock[0])
    outcomes: list[Outcome] = []
    failed_once: set[str] = set()

    async def handler(envelope: EventEnvelope) -> None:
        if envelope.id == live.id and str(envelope.id) not in failed_once:
            failed_once.add(str(envelope.id))
            raise ConnectionError("simulated transient database error")
        outcomes.append(await usage.handle(envelope))

    finops = await _connect(url, "finops")
    stop = asyncio.Event()
    task = asyncio.create_task(
        finops.consume(USAGE_REF, handler, stop=stop, retry_base_seconds=0.1)
    )
    for _ in range(100):
        if len(outcomes) >= 3:
            break
        await asyncio.sleep(0.1)
    stop.set()
    await asyncio.wait_for(task, 5)

    assert sorted(outcomes) == ["duplicate_usage", "skipped", "stored"]
    async with engine.connect() as conn:
        amounts = (await conn.execute(select(cost_lines.c.tenant_id, cost_lines.c.amount))).all()
        skipped = (await conn.execute(select(skipped_periods.c.tenant_id))).scalars().all()
        inbox = (await conn.execute(select(func.count()).select_from(event_inbox))).scalar_one()
    assert [tuple(row) for row in amounts] == [(TENANT_A, None)]
    assert skipped == [TENANT_B]
    assert inbox == 3

    licensing_broker = await _connect(url, "licensing")
    grant = EventEnvelope.new(
        LICENSE_REF,
        producer="licensing",
        tenant_id=TENANT_B,
        data={
            "grant_id": "f0000000-0000-4000-8000-000000000002",
            "entitlement": "finops",
            "status": "active",
            "valid_from": "2026-12-18T00:00:00Z",
            "valid_until": None,
            "changed_by": "operator",
        },
    )
    assert await licensing_broker.publish(grant) is True
    licenses = LicenseConsumer(engine, lambda: clock[0])
    applied: list[Outcome] = []

    async def on_license(envelope: EventEnvelope) -> None:
        applied.append(await licenses.handle(envelope))

    stop = asyncio.Event()
    task = asyncio.create_task(finops.consume(LICENSE_REF, on_license, stop=stop))
    for _ in range(100):
        if applied:
            break
        await asyncio.sleep(0.1)
    stop.set()
    await asyncio.wait_for(task, 5)
    assert applied == ["applied"]
    async with engine.connect() as conn:
        state = (
            await conn.execute(select(license_states.c.tenant_id, license_states.c.status))
        ).all()
    assert [tuple(row) for row in state] == [(TENANT_B, "active")]
    assert Decimal("0") == Decimal(0)
    for broker in (runtime, ingestion, licensing_broker, finops):
        await broker.close()
