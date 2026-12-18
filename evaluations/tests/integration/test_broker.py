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

from agentos_evaluations import worker
from agentos_evaluations.adapters.tables import agent_versions, event_outbox
from agentos_evaluations.main import Container
from tests.conftest import NORTHWIND, FakePlatform
from tests.integration.conftest import DIGEST_V1, validate_event, version_event
from tests.integration.test_flows import seed, supplied_run

MANIFEST = yaml.safe_load((Path(__file__).resolve().parents[2] / "module.yaml").read_text())
USERS = [
    BrokerUser(
        "evaluations",
        "evaluations-pw",
        publishes=MANIFEST["events"]["publishes"],
        consumes=MANIFEST["events"]["consumes"],
    ),
    BrokerUser("registry", "registry-pw", publishes=["agent.version.published.v1"]),
    BrokerUser("governance", "governance-pw", consumes=["evaluation.completed.v1"]),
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


async def test_worker_consumes_versions_and_relays_completed_evaluations(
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
    running = asyncio.create_task(worker.run(container, brokers["evaluations"], stop))
    received: list[EventEnvelope] = []

    async def collect(envelope: EventEnvelope) -> None:
        received.append(envelope)

    listening = asyncio.create_task(
        brokers["governance"].consume("evaluation.completed.v1", collect, stop=stop)
    )
    try:
        published = version_event(1, DIGEST_V1)
        assert await brokers["registry"].publish(published) is True
        assert await brokers["registry"].publish(published) is False
        await eventually(lambda: count(engine, agent_versions), 1)

        dataset_id, case_ids = await seed(client, platform)
        run = (await supplied_run(client, platform, dataset_id, case_ids, 1)).json()
        assert run["agent_digest"] == DIGEST_V1

        async def delivered() -> int:
            return len(received)

        await eventually(delivered, 1)
        await eventually(
            lambda: count(engine, event_outbox, event_outbox.c.published_at.is_(None)), 0
        )
        event = received[0]
        validate_event(event.model_dump(mode="json"))
        assert (event.type, event.producer, event.tenant_id, str(event.id)) == (
            "evaluation.completed",
            "evaluations",
            NORTHWIND,
            run["id"],
        )
        assert (event.data["suite_id"], event.data["outcome"], event.data["pass_rate"]) == (
            dataset_id,
            "passed",
            "1.0000",
        )
    finally:
        stop.set()
        await asyncio.wait_for(asyncio.gather(running, listening), timeout=15)
        for broker in brokers.values():
            await broker.close()
        await admin.close()
