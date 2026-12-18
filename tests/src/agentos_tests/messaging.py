"""Synthetic producer (registry) and consumer (marketplace) for messaging recovery tests.

`python -m agentos_tests.messaging crash-after-commit` runs a consumer that commits its side
effect and then dies before acknowledging, exactly like a process killed between the two.
"""

import asyncio
import os
import sys
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from uuid import UUID

from agentos_messaging import BrokerUser, EventEnvelope, JetStreamBroker, durable_name, nats_config
from agentos_messaging.outbox import claim, inbox_table, outbox_table
from sqlalchemy import Column, Integer, MetaData, Table, Uuid, insert, select
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

REF = "agent.registered.v1"
CONSUMER = durable_name("marketplace", REF)
TENANT = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b0a")
ADMIN_PASSWORD = "admin-test-only"
PASSWORDS = {"registry": "registry-test-only", "marketplace": "marketplace-test-only"}
ACK_WAIT_SECONDS = 2.0
CRASH_EXIT_CODE = 17


def broker_config() -> str:
    return nats_config(
        [
            BrokerUser("registry", PASSWORDS["registry"], publishes=[REF]),
            BrokerUser("marketplace", PASSWORDS["marketplace"], consumes=[REF]),
        ],
        ADMIN_PASSWORD,
    )


def event_id(n: int) -> UUID:
    return UUID(f"00000000-0000-4000-8000-{n:012d}")


def agent_registered(n: int) -> EventEnvelope:
    return EventEnvelope.new(
        REF,
        producer="registry",
        tenant_id=TENANT,
        event_id=event_id(n),
        data={"agent_id": str(uuid.uuid5(TENANT, str(n))), "kind": "native", "name": f"Agent {n}"},
    )


@dataclass(frozen=True)
class Store:
    engine: AsyncEngine
    outbox: Table
    inbox: Table
    listings: Table

    @classmethod
    def create(cls, database_url: str) -> "Store":
        metadata = MetaData()
        listings = Table(
            "listings",
            metadata,
            Column("seq", Integer, primary_key=True, autoincrement=True),
            Column("event_id", Uuid, nullable=False),
        )
        engine = create_async_engine(database_url)
        return cls(engine, outbox_table(metadata), inbox_table(metadata), listings)

    async def create_tables(self) -> None:
        async with self.engine.begin() as conn:
            await conn.run_sync(self.listings.metadata.create_all)

    async def listed(self) -> list[UUID]:
        async with self.engine.connect() as conn:
            rows = await conn.execute(
                select(self.listings.c.event_id).order_by(self.listings.c.seq)
            )
            return [row.event_id for row in rows]

    async def unpublished(self) -> list[UUID]:
        async with self.engine.connect() as conn:
            rows = await conn.execute(
                select(self.outbox.c.id)
                .where(self.outbox.c.published_at.is_(None))
                .order_by(self.outbox.c.created_at, self.outbox.c.id)
            )
            return [row.id for row in rows]

    async def project(self, envelope: EventEnvelope) -> bool:
        """The consumer's side effect: one listing per event, guarded by the inbox claim."""
        async with self.engine.begin() as conn:
            if not await claim(conn, self.inbox, envelope, CONSUMER):
                return False
            await conn.execute(insert(self.listings).values(event_id=envelope.id))
            return True


def recording_handler(store: Store, seen: list[UUID]) -> Callable[[EventEnvelope], Awaitable[None]]:
    async def handle(envelope: EventEnvelope) -> None:
        seen.append(envelope.id)
        await store.project(envelope)

    return handle


async def connect(url: str, service_id: str) -> JetStreamBroker:
    return await JetStreamBroker.connect(
        url, service_id=service_id, user=service_id, password=PASSWORDS[service_id]
    )


async def _crash_after_commit(broker_url: str, database_url: str) -> None:
    store = Store.create(database_url)
    broker = await connect(broker_url, "marketplace")

    async def handle(envelope: EventEnvelope) -> None:
        await store.project(envelope)
        os._exit(CRASH_EXIT_CODE)

    stop = asyncio.Event()
    await asyncio.wait_for(
        broker.consume(REF, handle, stop=stop, ack_wait_seconds=ACK_WAIT_SECONDS), timeout=30
    )


def main() -> None:
    if sys.argv[1:] != ["crash-after-commit"]:
        raise SystemExit("usage: python -m agentos_tests.messaging crash-after-commit")
    asyncio.run(
        _crash_after_commit(
            os.environ["AGENTOS_TEST_NATS_URL"], os.environ["AGENTOS_TEST_DATABASE_URL"]
        )
    )


if __name__ == "__main__":
    main()
