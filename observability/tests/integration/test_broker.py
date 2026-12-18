"""End to end through a real NATS JetStream server: catch-up, dedupe, redelivery, licensing."""

import asyncio
from collections.abc import Callable
from datetime import datetime

import nats
import pytest
from agentos_messaging import BrokerUser, EventEnvelope, JetStreamBroker, nats_config
from nats.js.api import StreamConfig
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_observability.adapters.licensing import EntitlementGate
from agentos_observability.adapters.tables import (
    event_inbox,
    runs,
    sessions,
    skipped_periods,
    usage_records,
)
from agentos_observability.application.projections import (
    REFS,
    RUN_REF,
    SESSION_REF,
    USAGE_REF,
    Outcome,
    Projector,
)
from tests.conftest import TENANT_A, TENANT_B, FakeLicensing, run_event, session_event, usage_event

pytestmark = pytest.mark.integration
USERS = [
    BrokerUser("runtime", "runtime-pw", publishes=[RUN_REF, USAGE_REF]),
    BrokerUser("ingestion", "ingestion-pw", publishes=[SESSION_REF, USAGE_REF]),
    BrokerUser("observability", "observability-pw", consumes=list(REFS)),
]


async def _connect(url: str, service_id: str) -> JetStreamBroker:
    return await JetStreamBroker.connect(
        url, service_id=service_id, user=service_id, password=f"{service_id}-pw"
    )


async def test_projections_catch_up_dedupe_and_survive_a_failed_delivery(
    nats_server: Callable[[str], str],
    engine: AsyncEngine,
    gate: EntitlementGate,
    licensing: FakeLicensing,
    clock: list[datetime],
) -> None:
    url = nats_server(nats_config(USERS, "admin-pw"))
    admin = await nats.connect(url, user="admin", password="admin-pw")
    await admin.jetstream().add_stream(
        StreamConfig(name="EVENTS", subjects=["events.>"], duplicate_window=120)
    )
    await admin.close()
    runtime = await _connect(url, "runtime")
    ingestion = await _connect(url, "ingestion")
    licensing.statuses[TENANT_A] = "active"
    run = run_event(run_id="run-1", usage_ids=["native:run-1:step-1"])
    usage = usage_event(usage_id="native:run-1:step-1", run_id="run-1")
    # Published before any consumer exists: durable consumers must catch up.
    assert await runtime.publish(run) is True
    assert await runtime.publish(usage) is True
    assert await runtime.publish(usage) is False
    assert await ingestion.publish(session_event()) is True
    assert await ingestion.publish(usage_event(TENANT_B, usage_id="native:run-b:step-1")) is True

    projector = Projector(engine, gate, lambda: clock[0])
    outcomes: list[Outcome] = []
    failed_once: set[str] = set()

    async def handler(envelope: EventEnvelope) -> None:
        if envelope.id == run.id and str(envelope.id) not in failed_once:
            failed_once.add(str(envelope.id))
            raise ConnectionError("simulated transient database error")
        outcomes.append(await projector.handle(envelope))

    observability = await _connect(url, "observability")
    stop = asyncio.Event()
    tasks = [
        asyncio.create_task(observability.consume(ref, handler, stop=stop, retry_base_seconds=0.1))
        for ref in REFS
    ]
    for _ in range(100):
        if len(outcomes) >= 4:
            break
        await asyncio.sleep(0.1)
    stop.set()
    await asyncio.wait_for(asyncio.gather(*tasks), 5)

    assert sorted(outcomes) == ["skipped", "stored", "stored", "stored"]
    assert failed_once == {str(run.id)}
    async with engine.connect() as conn:
        counts = [
            (await conn.execute(select(func.count()).select_from(table))).scalar_one()
            for table in (runs, usage_records, sessions, event_inbox)
        ]
        skipped = (
            await conn.execute(select(skipped_periods.c.tenant_id, skipped_periods.c.stream))
        ).all()
    assert counts == [1, 1, 1, 4]
    assert [tuple(row) for row in skipped] == [(TENANT_B, "usage")]
    for broker in (runtime, ingestion, observability):
        await broker.close()
