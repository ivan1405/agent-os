"""Durable consumer for approval decisions. Reconnects with backoff; readiness reports the link."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from agentos_messaging import EventEnvelope, JetStreamBroker

from agentos_distribution.settings import Settings

APPROVAL_DECIDED = "approval.decided.v1"
_log = logging.getLogger("agentos.distribution.events")


class ApprovalConsumer:
    def __init__(
        self, settings: Settings, handler: Callable[[EventEnvelope], Awaitable[None]]
    ) -> None:
        self._settings = settings
        self._handler = handler
        self._broker: JetStreamBroker | None = None

    async def check(self) -> None:
        if self._broker is None:
            raise ConnectionError("broker not connected")
        await self._broker.check()

    async def run(self, stop: asyncio.Event) -> None:
        delay = 1.0
        while not stop.is_set():
            try:
                self._broker = await JetStreamBroker.connect(
                    self._settings.nats_url,
                    service_id=self._settings.module_id,
                    user=self._settings.module_id,
                    password=self._settings.broker_password(),
                )
                delay = 1.0
                await self._broker.consume(
                    APPROVAL_DECIDED, self._handler, stop=stop, on_dead_letter=self._dead_letter
                )
            except Exception as exc:
                _log.warning(
                    "event consumer stopped; reconnecting",
                    extra={"fields": {"error_type": type(exc).__name__, "retry_in_s": delay}},
                )
                try:
                    await asyncio.wait_for(stop.wait(), timeout=delay)
                except TimeoutError:
                    pass
                delay = min(delay * 2, 30.0)
        await self.close()

    async def close(self) -> None:
        if self._broker is not None:
            await self._broker.close()
            self._broker = None

    async def _dead_letter(self, envelope: EventEnvelope, error: BaseException) -> None:
        _log.error(
            "approval decision dead-lettered",
            extra={"fields": {"event_id": str(envelope.id), "error_type": type(error).__name__}},
        )
