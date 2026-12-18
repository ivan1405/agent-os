"""Projection worker: initial catalog sync from the registry, then registry events, plus a
periodic resync that heals anything missed while the module was down."""

import asyncio
import contextlib
import logging
from typing import Protocol

import httpx
from agentos_messaging import EventEnvelope, EventHandler, JetStreamBroker
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from agentos_marketplace.adapters.repository import SqlUnitOfWork
from agentos_marketplace.application.errors import RegistryUnavailable
from agentos_marketplace.application.events import APPROVAL_DECIDED, REGISTRY_EVENTS
from agentos_marketplace.application.ports import RegistryGateway
from agentos_marketplace.application.revocations import ApprovalRevocationHandler
from agentos_marketplace.application.sync import CatalogSync, RegistryEventHandler
from agentos_marketplace.config import MODULE_ID, Settings
from agentos_marketplace.main import build_registry_client

_log = logging.getLogger("agentos.marketplace.worker")


class Subscriber(Protocol):
    async def consume(self, ref: str, handler: EventHandler, *, stop: asyncio.Event) -> None: ...


async def _sleep_or_stop(stop: asyncio.Event, seconds: float) -> None:
    with contextlib.suppress(TimeoutError):
        async with asyncio.timeout(seconds):
            await stop.wait()


async def sync_until_done(sync: CatalogSync, stop: asyncio.Event, retry_seconds: float) -> bool:
    attempt = 0
    while not stop.is_set():
        attempt += 1
        try:
            await sync.run_once()
            return True
        except RegistryUnavailable:
            _log.warning("registry unavailable for sync", extra={"fields": {"attempt": attempt}})
            await _sleep_or_stop(stop, min(retry_seconds * attempt, 30.0))
    return False


async def _periodic(sync: CatalogSync, stop: asyncio.Event, seconds: float) -> None:
    while not stop.is_set():
        await _sleep_or_stop(stop, seconds)
        if stop.is_set():
            return
        try:
            await sync.run_once()
        except RegistryUnavailable:
            _log.warning("periodic resync skipped: registry unavailable")


async def _dead_letter(envelope: EventEnvelope, error: BaseException) -> None:
    _log.error(
        "event dead-lettered",
        extra={
            "fields": {
                "event_id": str(envelope.id),
                "event": envelope.ref,
                "error_type": type(error).__name__,
            }
        },
    )


async def run_projection(
    registry: RegistryGateway,
    engine: AsyncEngine,
    broker: Subscriber,
    stop: asyncio.Event,
    *,
    resync_seconds: float,
    retry_seconds: float = 1.0,
) -> None:
    uow = SqlUnitOfWork(engine)
    sync = CatalogSync(registry, uow)
    if not await sync_until_done(sync, stop, retry_seconds):
        return
    registry_events = RegistryEventHandler(registry, uow)
    handlers: dict[str, EventHandler] = {ref: registry_events for ref in REGISTRY_EVENTS}
    handlers[APPROVAL_DECIDED] = ApprovalRevocationHandler(uow)
    tasks = [
        asyncio.create_task(broker.consume(ref, handler, stop=stop))
        for ref, handler in handlers.items()
    ]
    tasks.append(asyncio.create_task(_periodic(sync, stop, resync_seconds)))
    await asyncio.gather(*tasks)


async def run_worker(settings: Settings, stop: asyncio.Event) -> None:
    engine = create_async_engine(settings.database_url(), pool_pre_ping=True)
    async with httpx.AsyncClient() as http:
        registry = build_registry_client(settings, http)
        broker = await JetStreamBroker.connect(
            settings.nats_url,
            service_id=MODULE_ID,
            user=MODULE_ID,
            password=settings.broker_password(),
        )

        class _Subscriber:
            async def consume(
                self, ref: str, handler: EventHandler, *, stop: asyncio.Event
            ) -> None:
                await broker.consume(ref, handler, stop=stop, on_dead_letter=_dead_letter)

        try:
            await run_projection(
                registry, engine, _Subscriber(), stop, resync_seconds=settings.resync_seconds
            )
        finally:
            await broker.close()
            await engine.dispose()
