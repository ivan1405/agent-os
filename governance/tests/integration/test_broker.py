"""Worker against a real NATS 2.11 JetStream with the manifest's broker permissions."""

import asyncio
from collections.abc import Callable
from pathlib import Path
from typing import Any

import httpx
import nats
import yaml
from agentos_messaging import BrokerUser, EventEnvelope, JetStreamBroker, nats_config
from nats.js.api import StreamConfig
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_governance import worker
from agentos_governance.adapters.tables import agent_versions, evaluation_results, event_outbox
from agentos_governance.main import Container
from tests.conftest import ADA, GRACE, NORTHWIND, FakePlatform
from tests.integration.conftest import (
    AGENT,
    DIGEST_V1,
    evaluation_event,
    validate_event,
    version_event,
)

MANIFEST = yaml.safe_load((Path(__file__).resolve().parents[2] / "module.yaml").read_text())
USERS = [
    BrokerUser(
        "governance",
        "governance-pw",
        publishes=MANIFEST["events"]["publishes"],
        consumes=MANIFEST["events"]["consumes"],
    ),
    BrokerUser("registry", "registry-pw", publishes=["agent.version.published.v1"]),
    BrokerUser("evaluations", "evaluations-pw", publishes=["evaluation.completed.v1"]),
    BrokerUser("distribution", "distribution-pw", consumes=["approval.decided.v1"]),
]


async def eventually(probe: Callable[[], Any], expected: Any, within: float = 15.0) -> None:
    deadline = asyncio.get_running_loop().time() + within
    while True:
        value = await probe()
        if value == expected or asyncio.get_running_loop().time() > deadline:
            assert value == expected
            return
        await asyncio.sleep(0.2)


async def count(engine: AsyncEngine, table: Any, *where: Any) -> int:
    async with engine.connect() as conn:
        return int(await conn.scalar(select(func.count()).select_from(table).where(*where)) or 0)


async def test_worker_consumes_projections_and_relays_decisions(
    nats_server: Callable[[str], str],
    container: Container,
    client: httpx.AsyncClient,
    platform: FakePlatform,
    engine: AsyncEngine,
) -> None:
    url = nats_server(nats_config(USERS, "admin-pw"))
    admin = await nats.connect(url, user="admin", password="admin-pw")
    await admin.jetstream().add_stream(
        StreamConfig(name="EVENTS", subjects=["events.>"], duplicate_window=120)
    )
    brokers = {
        user.service_id: await JetStreamBroker.connect(
            url, service_id=user.service_id, user=user.service_id, password=user.password
        )
        for user in USERS
    }
    stop = asyncio.Event()
    running = asyncio.create_task(worker.run(container, brokers["governance"], stop))
    received: list[EventEnvelope] = []

    async def collect(envelope: EventEnvelope) -> None:
        received.append(envelope)

    listening = asyncio.create_task(
        brokers["distribution"].consume("approval.decided.v1", collect, stop=stop)
    )
    try:
        published = version_event(1, DIGEST_V1)
        assert await brokers["registry"].publish(published) is True
        assert await brokers["registry"].publish(published) is False
        assert await brokers["evaluations"].publish(evaluation_event(1, "passed", 1)) is True
        await eventually(lambda: count(engine, agent_versions), 1)
        await eventually(lambda: count(engine, evaluation_results), 1)

        approval = await client.post(
            "/api/v1/governance/approvals",
            json={"agent_id": str(AGENT), "agent_version": 1, "action": "agent.distribute"},
            headers=platform.user(GRACE, NORTHWIND, "builder"),
        )
        decided = await client.post(
            f"/api/v1/governance/approvals/{approval.json()['id']}/decision",
            json={"decision": "approved"},
            headers=platform.user(ADA, NORTHWIND, "admin"),
        )
        assert decided.json()["status"] == "approved"

        async def delivered() -> int:
            return len(received)

        await eventually(delivered, 1)
        await eventually(
            lambda: count(engine, event_outbox, event_outbox.c.published_at.is_(None)), 0
        )
        event = received[0]
        validate_event(event.model_dump(mode="json"))
        assert (event.type, event.producer, event.tenant_id) == (
            "approval.decided",
            "governance",
            NORTHWIND,
        )
        assert event.data["approval_id"] == approval.json()["id"]
        assert event.data["decision"] == "approved"
    finally:
        stop.set()
        await asyncio.wait_for(asyncio.gather(running, listening), timeout=15)
        for broker in brokers.values():
            await broker.close()
        await admin.close()
