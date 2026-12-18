"""Background process: executes queued runs and relays the outbox to NATS."""

import asyncio
import logging
import os
import signal
import socket

from agentos_messaging import JetStreamBroker
from agentos_messaging.outbox import OutboxRelay
from agentos_service_kit import configure_logging, read_secret

from agentos_runtime.adapters.store import RunStore
from agentos_runtime.adapters.tables import outbox
from agentos_runtime.application.executor import Executor
from agentos_runtime.config import MODULE_ID, Settings
from agentos_runtime.main import Wiring, wire

_log = logging.getLogger("agentos.runtime.worker")


def build_executor(w: Wiring, worker_id: str) -> Executor:
    return Executor(
        RunStore(w.engine),
        w.gateway,
        w.registry,
        w.requirements,
        w.governance,
        w.licensing,
        w.rates,
        worker_id=worker_id,
    )


async def work(executor: Executor, stop: asyncio.Event, idle_seconds: float = 0.5) -> None:
    while not stop.is_set():
        try:
            busy = await executor.run_once()
        except Exception:
            _log.exception("worker iteration failed")
            busy = False
        if not busy:
            try:
                await asyncio.wait_for(stop.wait(), timeout=idle_seconds)
            except TimeoutError:
                pass


async def run_worker(settings: Settings) -> None:
    configure_logging(MODULE_ID, settings.log_level)
    w = wire(settings)
    broker = await JetStreamBroker.connect(
        settings.nats_url,
        service_id=MODULE_ID,
        user=MODULE_ID,
        password=read_secret(settings.secrets_dir / "broker_password"),
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    host = f"{socket.gethostname()}-{os.getpid()}"
    relay = OutboxRelay(w.engine, outbox, broker)
    _log.info("worker started", extra={"fields": {"concurrency": settings.worker_concurrency}})
    try:
        await asyncio.gather(
            relay.run(stop),
            *(
                work(build_executor(w, f"{host}-{index}"), stop)
                for index in range(settings.worker_concurrency)
            ),
        )
    finally:
        await broker.close()
        await w.http.aclose()
        await w.engine.dispose()
