"""Background process: usage and license consumers, backfill runner and consumer heartbeat."""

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

from agentos_finops.adapters.exports import HttpUsageExport
from agentos_finops.adapters.licensing import EntitlementGate
from agentos_finops.adapters.list_prices import bundled_list_prices
from agentos_finops.adapters.tables import backfills, consumer_heartbeats
from agentos_finops.application.backfill import BackfillRunner
from agentos_finops.application.ingest import (
    ATTRIBUTION_CONSUMER,
    ATTRIBUTION_REF,
    ENTITLEMENT,
    LICENSE_CONSUMER,
    LICENSE_REF,
    USAGE_CONSUMER,
    USAGE_REF,
    AttributionConsumer,
    LicenseConsumer,
    UsageConsumer,
)
from agentos_finops.application.list_prices import ListPricer
from agentos_finops.main import create_engine
from agentos_finops.settings import MODULE_ID, Settings

_log = logging.getLogger("agentos.finops.worker")


async def heartbeat(engine: AsyncEngine, broker: JetStreamBroker, stop: asyncio.Event) -> None:
    while not stop.is_set():
        if broker.connected:
            try:
                async with engine.begin() as conn:
                    for consumer in (USAGE_CONSUMER, ATTRIBUTION_CONSUMER, LICENSE_CONSUMER):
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


async def list_price_loop(pricer: ListPricer, stop: asyncio.Event) -> None:
    while not stop.is_set():
        try:
            if changed := await pricer.run_once():
                _log.info("list prices applied", extra={"fields": {"lines": changed}})
        except Exception:
            _log.error("list pricing failed", exc_info=True)
        try:
            await asyncio.wait_for(stop.wait(), timeout=30)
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
        usage = UsageConsumer(engine, gate)
        attributions = AttributionConsumer(engine, gate)
        licenses = LicenseConsumer(engine)
        runner = BackfillRunner(engine, gate, sources)
        pricer = ListPricer(engine, gate, bundled_list_prices()) if settings.list_prices else None
        broker = await connect_broker(settings, stop)
        if broker is None:
            return
        await requeue_interrupted(engine)

        async def on_usage(envelope: EventEnvelope) -> None:
            await usage.handle(envelope)

        async def on_attribution(envelope: EventEnvelope) -> None:
            await attributions.handle(envelope)

        async def on_license(envelope: EventEnvelope) -> None:
            await licenses.handle(envelope)

        _log.info("worker started", extra={"fields": {"sources": sorted(settings.usage_sources)}})
        try:
            await asyncio.gather(
                broker.consume(USAGE_REF, on_usage, stop=stop, on_dead_letter=usage.on_dead_letter),
                broker.consume(
                    ATTRIBUTION_REF,
                    on_attribution,
                    stop=stop,
                    on_dead_letter=attributions.on_dead_letter,
                ),
                broker.consume(LICENSE_REF, on_license, stop=stop),
                backfill_loop(runner, stop),
                heartbeat(engine, broker, stop),
                *([list_price_loop(pricer, stop)] if pricer else []),
            )
        finally:
            await broker.close()
    finally:
        await http.aclose()
        await engine.dispose()
