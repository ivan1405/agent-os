"""Background worker: outbox relay plus idempotent consumers for versions and evaluations."""

import asyncio
import logging
import signal

from agentos_messaging import EventEnvelope, JetStreamBroker
from agentos_messaging.outbox import OutboxRelay

from agentos_governance.adapters.tables import event_outbox
from agentos_governance.application.service import MODULE_ID
from agentos_governance.main import Container, build_container
from agentos_governance.settings import Settings

_log = logging.getLogger("agentos.governance.worker")


async def _dead_letter(envelope: EventEnvelope, exc: BaseException) -> None:
    _log.error(
        "event dead-lettered",
        extra={
            "fields": {
                "event_id": str(envelope.id),
                "event": envelope.ref,
                "error_type": type(exc).__name__,
            }
        },
    )


async def run(container: Container, broker: JetStreamBroker, stop: asyncio.Event) -> None:
    service = container.service
    relay = OutboxRelay(container.engine, event_outbox, broker)
    await asyncio.gather(
        relay.run(stop),
        broker.consume(
            "agent.version.published.v1",
            service.on_version_published,
            stop=stop,
            on_dead_letter=_dead_letter,
        ),
        broker.consume(
            "evaluation.completed.v1",
            service.on_evaluation_completed,
            stop=stop,
            on_dead_letter=_dead_letter,
        ),
    )


async def main(settings: Settings) -> None:
    container = build_container(settings)
    broker = await JetStreamBroker.connect(
        settings.nats_url,
        service_id=MODULE_ID,
        user=MODULE_ID,
        password=settings.secret("broker_password"),
    )
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGTERM, signal.SIGINT):
        loop.add_signal_handler(sig, stop.set)
    _log.info("worker started")
    try:
        await run(container, broker, stop)
    finally:
        await broker.close()
        await container.aclose()
