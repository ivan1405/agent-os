"""Transactional outbox and consumer inbox on SQLAlchemy Core. Install the `sqlalchemy` extra."""

import asyncio
import logging
from datetime import UTC, datetime

from sqlalchemy import (
    Column,
    DateTime,
    Index,
    MetaData,
    String,
    Table,
    Uuid,
    func,
    insert,
    select,
    text,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from agentos_messaging.envelope import EventEnvelope
from agentos_messaging.jetstream import Publisher

_log = logging.getLogger("agentos.outbox")


def outbox_table(metadata: MetaData) -> Table:
    return Table(
        "event_outbox",
        metadata,
        Column("id", Uuid, primary_key=True),
        Column("subject", String(200), nullable=False),
        Column("payload", JSONB, nullable=False),
        Column("created_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
        Column("published_at", DateTime(timezone=True), nullable=True),
        Index(
            "ix_event_outbox_unpublished",
            "created_at",
            postgresql_where=text("published_at IS NULL"),
        ),
    )


def inbox_table(metadata: MetaData) -> Table:
    return Table(
        "event_inbox",
        metadata,
        Column("event_id", Uuid, primary_key=True),
        Column("consumer", String(160), primary_key=True),
        Column("processed_at", DateTime(timezone=True), nullable=False, server_default=func.now()),
    )


async def enqueue(conn: AsyncConnection, outbox: Table, envelope: EventEnvelope) -> None:
    """Write the event in the caller's transaction; the relay publishes it after commit."""
    await conn.execute(
        insert(outbox).values(
            id=envelope.id, subject=envelope.subject, payload=envelope.model_dump(mode="json")
        )
    )


async def claim(
    conn: AsyncConnection, inbox: Table, envelope: EventEnvelope, consumer: str
) -> bool:
    """Record the event as processed in the caller's transaction. False means already processed."""
    result = await conn.execute(
        pg_insert(inbox)
        .values(event_id=envelope.id, consumer=consumer)
        .on_conflict_do_nothing()
        .returning(inbox.c.event_id)
    )
    return result.first() is not None


class OutboxRelay:
    def __init__(
        self,
        engine: AsyncEngine,
        outbox: Table,
        publisher: Publisher,
        *,
        batch: int = 100,
        idle_seconds: float = 0.5,
    ) -> None:
        self._engine = engine
        self._outbox = outbox
        self._publisher = publisher
        self._batch = batch
        self._idle = idle_seconds

    async def publish_pending(self) -> int:
        async with self._engine.begin() as conn:
            rows = (
                await conn.execute(
                    select(self._outbox.c.id, self._outbox.c.payload)
                    .where(self._outbox.c.published_at.is_(None))
                    .order_by(self._outbox.c.created_at)
                    .limit(self._batch)
                    .with_for_update(skip_locked=True)
                )
            ).all()
            for row in rows:
                await self._publisher.publish(EventEnvelope.model_validate(row.payload))
            if rows:
                await conn.execute(
                    update(self._outbox)
                    .where(self._outbox.c.id.in_([row.id for row in rows]))
                    .values(published_at=datetime.now(UTC))
                )
            return len(rows)

    async def run(self, stop: asyncio.Event) -> None:
        failures = 0
        while not stop.is_set():
            try:
                published = await self.publish_pending()
                failures = 0
            except Exception:
                failures += 1
                _log.warning("outbox relay failed; retrying", exc_info=True)
                published = 0
            if published == 0:
                delay = self._idle if failures == 0 else min(2**failures, 30)
                try:
                    await asyncio.wait_for(stop.wait(), timeout=delay)
                except TimeoutError:
                    pass
