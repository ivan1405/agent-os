"""Background process: projection consumers, backfill runner and consumer heartbeat."""

import asyncio
import logging
import signal
from datetime import UTC, datetime

import httpx
from agentos_auth import EntitlementClient, ServiceTokenProvider
from agentos_messaging import EventEnvelope, JetStreamBroker
from sqlalchemy import update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_observability.adapters.exports import HttpUsageExport
from agentos_observability.adapters.licensing import EntitlementGate
from agentos_observability.adapters.tables import backfills, consumer_heartbeats
from agentos_observability.application.backfill import BackfillRunner
from agentos_observability.application.projections import CONSUMERS, ENTITLEMENT, REFS, Projector
from agentos_observability.main import create_engine
from agentos_observability.settings import MODULE_ID, Settings

_log = logging.getLogger("agentos.observability.worker")


async def heartbeat(engine: AsyncEngine, broker: JetStreamBroker, stop: asyncio.Event) -> None:
    while not stop.is_set():
        if broker.connected:
            try:
                async with engine.begin() as conn:
                    for consumer in CONSUMERS.values():
                        statement = pg_insert(consumer_heartbeats).values(
                            consumer=consumer, last_seen_at=datetime.now(UTC)
                        )
                        await conn.execute(
                            statement.on_conflict_do_update(
                                index_elements=["consumer"],
                                set_={"last_seen_at": statement.excluded.last_seen_at},
                            )
                        )
            except Exception:
                _log.warning("heartbeat failed", exc_info=True)
        try:
            await asyncio.wait_for(stop.wait(), timeout=5)
        except TimeoutError:
            pass


async def backfill_loop(runner: BackfillRunner, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            await runner.run_pending()
        except Exception:
            _log.error("backfill runner failed", exc_info=True)
        try:
            await asyncio.wait_for(stop.wait(), timeout=2)
        except TimeoutError:
            pass


async def requeue_interrupted(engine: AsyncEngine) -> None:
    """A backfill left running by a stopped worker is safe to rerun: storage is idempotent."""
    async with engine.begin() as conn:
        await conn.execute(
            update(backfills).where(backfills.c.status == "running").values(status="queued")
        )


async def connect_broker(settings: Settings, stop: asyncio.Event) -> JetStreamBroker | None:
    password = settings.secret("broker_password")
    delay = 1.0
    while not stop.is_set():
        try:
            return await JetStreamBroker.connect(
                settings.nats_url, service_id=MODULE_ID, user=MODULE_ID, password=password
            )
        except Exception as exc:
            _log.warning("broker unavailable", extra={"fields": {"error_type": type(exc).__name__}})
            try:
                await asyncio.wait_for(stop.wait(), timeout=delay)
            except TimeoutError:
                delay = min(delay * 2, 30.0)
    return None


async def run_worker(settings: Settings) -> None:
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    engine = create_engine(settings)
    http = httpx.AsyncClient()
    try:
        tokens = ServiceTokenProvider(
            settings.identity_url, MODULE_ID, settings.secret("service_secret"), http
        )
        gate = EntitlementGate(EntitlementClient(settings.licensing_url, tokens, http), ENTITLEMENT)
        sources = [
            HttpUsageExport(name, url, tokens, http) for name, url in settings.usage_sources.items()
        ]
        projector = Projector(engine, gate)
        runner = BackfillRunner(engine, gate, sources)
        broker = await connect_broker(settings, stop)
        if broker is None:
            return
        await requeue_interrupted(engine)

        async def on_event(envelope: EventEnvelope) -> None:
            await projector.handle(envelope)

        _log.info("worker started", extra={"fields": {"sources": sorted(settings.usage_sources)}})
        try:
            await asyncio.gather(
                *(
                    broker.consume(
                        ref, on_event, stop=stop, on_dead_letter=projector.on_dead_letter
                    )
                    for ref in REFS
                ),
                backfill_loop(runner, stop),
                heartbeat(engine, broker, stop),
            )
        finally:
            await broker.close()
    finally:
        await http.aclose()
        await engine.dispose()
