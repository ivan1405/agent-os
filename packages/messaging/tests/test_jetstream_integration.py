import asyncio
from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID

import nats
import pytest
from nats.js.api import StreamConfig
from sqlalchemy import MetaData, select
from sqlalchemy.ext.asyncio import create_async_engine

from agentos_messaging import BrokerUser, EventEnvelope, JetStreamBroker, nats_config
from agentos_messaging.outbox import OutboxRelay, claim, enqueue, inbox_table, outbox_table

pytestmark = pytest.mark.integration
TENANT = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
USERS = [
    BrokerUser("registry", "registry-pw", publishes=["agent.registered.v1"]),
    BrokerUser("marketplace", "marketplace-pw", consumes=["agent.registered.v1"]),
]


async def _start(factory: Callable[[str], str]) -> str:
    url = factory(nats_config(USERS, "admin-pw"))
    admin = await nats.connect(url, user="admin", password="admin-pw")
    await admin.jetstream().add_stream(
        StreamConfig(name="EVENTS", subjects=["events.>"], duplicate_window=120)
    )
    await admin.close()
    return url


def _event(name: str = "Invoice triage") -> EventEnvelope:
    return EventEnvelope.new(
        "agent.registered.v1",
        producer="registry",
        tenant_id=TENANT,
        data={"agent_id": "7a1b2c3d-0000-4000-8000-00000000000a", "kind": "native", "name": name},
    )


async def _collect(
    broker: JetStreamBroker,
    handler: Callable[[EventEnvelope], Awaitable[None]],
    until: Callable[[], bool],
    **kwargs: Any,
) -> None:
    stop = asyncio.Event()
    task = asyncio.create_task(broker.consume("agent.registered.v1", handler, stop=stop, **kwargs))
    for _ in range(100):
        if until():
            break
        await asyncio.sleep(0.1)
    stop.set()
    await asyncio.wait_for(task, 5)


async def test_published_event_reaches_consumer_once_despite_duplicate_publish(
    nats_server_factory: Callable[[str], str],
) -> None:
    url = await _start(nats_server_factory)
    producer = await JetStreamBroker.connect(
        url, service_id="registry", user="registry", password="registry-pw"
    )
    consumer = await JetStreamBroker.connect(
        url, service_id="marketplace", user="marketplace", password="marketplace-pw"
    )
    event = _event()
    assert await producer.publish(event) is True
    assert await producer.publish(event) is False
    received: list[EventEnvelope] = []

    async def handle(envelope: EventEnvelope) -> None:
        received.append(envelope)

    await _collect(consumer, handle, lambda: len(received) >= 1)
    await asyncio.sleep(0.3)
    assert received == [event]
    await producer.close()
    await consumer.close()


async def test_failing_handler_retries_then_dead_letters(
    nats_server_factory: Callable[[str], str],
) -> None:
    url = await _start(nats_server_factory)
    producer = await JetStreamBroker.connect(
        url, service_id="registry", user="registry", password="registry-pw"
    )
    consumer = await JetStreamBroker.connect(
        url, service_id="marketplace", user="marketplace", password="marketplace-pw"
    )
    event = _event()
    await producer.publish(event)
    attempts: list[UUID] = []
    dead: list[tuple[UUID, str]] = []

    async def handle(envelope: EventEnvelope) -> None:
        attempts.append(envelope.id)
        raise RuntimeError("projection store down")

    async def dead_letter(envelope: EventEnvelope, exc: BaseException) -> None:
        dead.append((envelope.id, str(exc)))

    await _collect(
        consumer, handle, lambda: bool(dead), max_deliver=3, on_dead_letter=dead_letter,
        retry_base_seconds=0.05,
    )  # fmt: skip
    assert attempts == [event.id, event.id, event.id]
    assert dead == [(event.id, "projection store down")]
    await producer.close()
    await consumer.close()


async def test_broker_rejects_publishing_events_the_module_does_not_own(
    nats_server_factory: Callable[[str], str],
) -> None:
    url = await _start(nats_server_factory)
    marketplace = await JetStreamBroker.connect(
        url, service_id="marketplace", user="marketplace", password="marketplace-pw"
    )
    with pytest.raises(Exception):  # noqa: B017 - nats reports a permissions violation or timeout
        await marketplace.publish(_event())
    await marketplace.close()


async def test_broker_rejects_consumers_for_events_the_module_does_not_consume(
    nats_server_factory: Callable[[str], str],
) -> None:
    url = await _start(nats_server_factory)
    registry = await JetStreamBroker.connect(
        url, service_id="registry", user="registry", password="registry-pw"
    )

    async def handle(envelope: EventEnvelope) -> None:
        return None

    with pytest.raises(Exception):  # noqa: B017
        await asyncio.wait_for(
            registry.consume("agent.registered.v1", handle, stop=asyncio.Event()), 8
        )
    await registry.close()


async def test_outbox_publishes_only_committed_events_and_inbox_dedupes(
    nats_server_factory: Callable[[str], str], database_url: str
) -> None:
    url = await _start(nats_server_factory)
    producer = await JetStreamBroker.connect(
        url, service_id="registry", user="registry", password="registry-pw"
    )
    engine = create_async_engine(database_url)
    metadata = MetaData()
    outbox = outbox_table(metadata)
    inbox = inbox_table(metadata)
    async with engine.begin() as conn:
        await conn.run_sync(metadata.drop_all)
        await conn.run_sync(metadata.create_all)

    rolled_back, committed = _event("rolled back"), _event("committed")
    async with engine.connect() as conn:
        transaction = await conn.begin()
        await enqueue(conn, outbox, rolled_back)
        await transaction.rollback()
    async with engine.begin() as conn:
        await enqueue(conn, outbox, committed)

    relay = OutboxRelay(engine, outbox, producer)
    assert await relay.publish_pending() == 1
    assert await relay.publish_pending() == 0
    async with engine.connect() as conn:
        published = (await conn.execute(select(outbox.c.id, outbox.c.published_at))).all()
    assert [(row.id, row.published_at is not None) for row in published] == [(committed.id, True)]

    async with engine.begin() as conn:
        assert await claim(conn, inbox, committed, "marketplace__agent_registered_v1") is True
        assert await claim(conn, inbox, committed, "marketplace__agent_registered_v1") is False
        assert await claim(conn, inbox, committed, "observability__agent_registered_v1") is True

    consumer = await JetStreamBroker.connect(
        url, service_id="marketplace", user="marketplace", password="marketplace-pw"
    )
    received: list[str] = []

    async def handle(envelope: EventEnvelope) -> None:
        received.append(envelope.data["name"])

    await _collect(consumer, handle, lambda: bool(received))
    assert received == ["committed"]
    async with engine.begin() as conn:
        await conn.run_sync(metadata.drop_all)
    await engine.dispose()
    await producer.close()
    await consumer.close()
