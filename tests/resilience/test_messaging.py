"""Recovery of the shared messaging runtime (outbox, JetStream, inbox) on real NATS and PostgreSQL."""

import asyncio
import os
import subprocess
import sys
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any
from uuid import UUID

import nats
import pytest
from agentos_messaging import STREAM, EventEnvelope
from agentos_messaging.outbox import OutboxRelay, enqueue
from nats.js.api import ConsumerInfo, StreamConfig

from agentos_tests.containers import NatsServer
from agentos_tests.messaging import (
    ACK_WAIT_SECONDS,
    ADMIN_PASSWORD,
    CONSUMER,
    CRASH_EXIT_CODE,
    REF,
    Store,
    agent_registered,
    broker_config,
    connect,
    event_id,
    recording_handler,
)

pytestmark = pytest.mark.slow


@pytest.fixture
async def broker_url(nats_server: NatsServer) -> str:
    nats_server.config.write_text(broker_config())
    nats_server.start()
    admin = await nats.connect(nats_server.url, user="admin", password=ADMIN_PASSWORD)
    await admin.jetstream().add_stream(
        StreamConfig(name=STREAM, subjects=["events.>"], duplicate_window=120)
    )
    await admin.close()
    return nats_server.url


@pytest.fixture
async def store(database_url: str) -> AsyncIterator[Store]:
    store = Store.create(database_url)
    await store.create_tables()
    yield store
    await store.engine.dispose()


async def eventually(check: Callable[[], Awaitable[bool]], within: float = 30.0) -> None:
    deadline = asyncio.get_running_loop().time() + within
    while not await check():
        if asyncio.get_running_loop().time() > deadline:
            raise AssertionError(f"condition not met within {within}s")
        await asyncio.sleep(0.2)


async def consumer_info(url: str) -> ConsumerInfo:
    admin = await nats.connect(url, user="admin", password=ADMIN_PASSWORD)
    try:
        return await admin.jetstream().consumer_info(STREAM, CONSUMER)
    finally:
        await admin.close()


async def stream_messages(url: str) -> int:
    admin = await nats.connect(url, user="admin", password=ADMIN_PASSWORD)
    try:
        return (await admin.jetstream().stream_info(STREAM)).state.messages
    finally:
        await admin.close()


@asynccontextmanager
async def consuming(
    url: str, handler: Callable[[EventEnvelope], Awaitable[None]], **options: Any
) -> AsyncIterator[None]:
    broker = await connect(url, "marketplace")
    stop = asyncio.Event()
    task = asyncio.create_task(broker.consume(REF, handler, stop=stop, **options))
    try:
        yield
    finally:
        stop.set()
        await asyncio.wait_for(task, 10)
        await broker.close()


async def test_stopped_consumer_catches_up_after_restart(broker_url: str, store: Store) -> None:
    publisher = await connect(broker_url, "registry")
    seen: list[UUID] = []
    async with consuming(broker_url, recording_handler(store, seen)):
        assert await publisher.publish(agent_registered(1)) is True
        await eventually(lambda: _equals(store.listed(), [event_id(1)]))

    for n in (2, 3, 4):
        assert await publisher.publish(agent_registered(n)) is True
    assert (await consumer_info(broker_url)).num_pending == 3

    async with consuming(broker_url, recording_handler(store, seen)):
        await eventually(lambda: _equals(store.listed(), [event_id(n) for n in (1, 2, 3, 4)]))
    assert seen == [event_id(1), event_id(2), event_id(3), event_id(4)]
    assert (await consumer_info(broker_url)).num_pending == 0
    await publisher.close()


async def test_outbox_delivers_committed_events_after_broker_outage(
    nats_server: NatsServer, broker_url: str, store: Store
) -> None:
    async with store.engine.begin() as conn:
        await enqueue(conn, store.outbox, agent_registered(1))
        await enqueue(conn, store.outbox, agent_registered(2))
    publisher = await connect(broker_url, "registry")
    relay = OutboxRelay(store.engine, store.outbox, publisher)

    nats_server.stop()
    with pytest.raises((TimeoutError, nats.errors.Error)):
        await relay.publish_pending()
    assert await store.unpublished() == [event_id(1), event_id(2)]

    stop = asyncio.Event()
    relay_task = asyncio.create_task(relay.run(stop))
    await asyncio.sleep(1)
    nats_server.start()
    await eventually(lambda: _equals(store.unpublished(), []), within=90)
    stop.set()
    await asyncio.wait_for(relay_task, 30)

    seen: list[UUID] = []
    async with consuming(broker_url, recording_handler(store, seen)):
        await eventually(lambda: _equals(store.listed(), [event_id(1), event_id(2)]))
    assert await stream_messages(broker_url) == 2
    assert seen == [event_id(1), event_id(2)]
    await publisher.close()


async def test_duplicate_delivery_has_no_duplicate_side_effect(
    broker_url: str, store: Store
) -> None:
    envelope = agent_registered(1)
    admin = await nats.connect(broker_url, user="admin", password=ADMIN_PASSWORD)
    for message_id in ("original", "replayed-outside-dedup-window"):
        await admin.jetstream().publish(
            envelope.subject,
            envelope.encode(),
            stream=STREAM,
            headers={"Nats-Msg-Id": f"{envelope.id}-{message_id}"},
        )
    await admin.close()
    assert await stream_messages(broker_url) == 2

    seen: list[UUID] = []
    async with consuming(broker_url, recording_handler(store, seen)):
        await eventually(lambda: _length(seen, 2))
        await eventually(lambda: _acked(broker_url, 2))
    assert seen == [event_id(1), event_id(1)]
    assert await store.listed() == [event_id(1)]


async def test_crash_between_commit_and_ack_redelivers_without_duplicate_effect(
    broker_url: str, database_url: str, store: Store
) -> None:
    publisher = await connect(broker_url, "registry")
    assert await publisher.publish(agent_registered(1)) is True
    await publisher.close()

    crashed = await asyncio.to_thread(
        subprocess.run,
        [sys.executable, "-m", "agentos_tests.messaging", "crash-after-commit"],
        env={
            **os.environ,
            "AGENTOS_TEST_NATS_URL": broker_url,
            "AGENTOS_TEST_DATABASE_URL": database_url,
        },
        capture_output=True,
        text=True,
        timeout=60,
    )
    assert crashed.returncode == CRASH_EXIT_CODE, crashed.stderr[-2000:]
    assert await store.listed() == [event_id(1)]
    unacked = await consumer_info(broker_url)
    assert (unacked.delivered.stream_seq, unacked.ack_floor.stream_seq) == (1, 0)

    seen: list[UUID] = []
    async with consuming(
        broker_url, recording_handler(store, seen), ack_wait_seconds=ACK_WAIT_SECONDS
    ):
        await eventually(lambda: _acked(broker_url, 1))
    assert seen == [event_id(1)]
    assert await store.listed() == [event_id(1)]
    redelivered = await consumer_info(broker_url)
    assert (
        redelivered.delivered.consumer_seq,
        redelivered.num_ack_pending,
        redelivered.num_pending,
    ) == (2, 0, 0)


async def _equals(actual: Awaitable[list[UUID]], expected: list[UUID]) -> bool:
    return await actual == expected


async def _length(items: list[UUID], expected: int) -> bool:
    return len(items) == expected


async def _acked(url: str, stream_seq: int) -> bool:
    info = await consumer_info(url)
    return info.ack_floor.stream_seq == stream_seq and info.num_ack_pending == 0
