"""Outbox relay and expiry sweep, run inside the API process."""

import asyncio
import logging
from collections.abc import Awaitable, Callable

from agentos_messaging import Publisher
from agentos_messaging.outbox import OutboxRelay
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_licensing.adapters.tables import outbox
from agentos_licensing.application.service import LicensingService

_log = logging.getLogger("agentos.licensing.background")
PublisherFactory = Callable[[], Awaitable[Publisher]]


class BackgroundJobs:
    def __init__(
        self,
        engine: AsyncEngine,
        service: LicensingService,
        connect: PublisherFactory,
        *,
        expiry_interval_seconds: float = 30.0,
        relay_idle_seconds: float = 0.5,
        reconnect_seconds: float = 2.0,
        connect_timeout_seconds: float = 10.0,
    ) -> None:
        self._engine = engine
        self._service = service
        self._connect = connect
        self._expiry_interval = expiry_interval_seconds
        self._relay_idle = relay_idle_seconds
        self._reconnect = reconnect_seconds
        self._connect_timeout = connect_timeout_seconds
        self._stop = asyncio.Event()
        self._tasks: list[asyncio.Task[None]] = []
        self.publisher: Publisher | None = None

    def start(self) -> None:
        self._stop.clear()
        self._tasks = [
            asyncio.create_task(self._relay(), name="licensing-outbox-relay"),
            asyncio.create_task(self._expiry(), name="licensing-expiry"),
        ]

    async def stop(self, grace_seconds: float = 5.0) -> None:
        self._stop.set()
        if self._tasks:
            _, pending = await asyncio.wait(self._tasks, timeout=grace_seconds)
            for task in pending:
                task.cancel()
            await asyncio.gather(*self._tasks, return_exceptions=True)
        close = getattr(self.publisher, "close", None)
        if close is not None:
            await close()

    async def check_broker(self) -> None:
        if self.publisher is None:
            raise ConnectionError("broker not connected")
        check = getattr(self.publisher, "check", None)
        if check is not None:
            await check()

    async def _sleep(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._stop.wait(), timeout=seconds)
        except TimeoutError:
            pass

    async def _relay(self) -> None:
        while self.publisher is None and not self._stop.is_set():
            try:
                self.publisher = await asyncio.wait_for(self._connect(), self._connect_timeout)
            except Exception as exc:
                _log.warning(
                    "broker connection failed; retrying",
                    extra={"fields": {"error_type": type(exc).__name__}},
                )
                await self._sleep(self._reconnect)
        if self.publisher is None:
            return
        relay = OutboxRelay(self._engine, outbox, self.publisher, idle_seconds=self._relay_idle)
        await relay.run(self._stop)

    async def _expiry(self) -> None:
        while not self._stop.is_set():
            try:
                expired = await self._service.expire_due()
                if expired:
                    _log.info("grants expired", extra={"fields": {"count": expired}})
            except Exception as exc:
                _log.warning(
                    "expiry sweep failed", extra={"fields": {"error_type": type(exc).__name__}}
                )
            await self._sleep(self._expiry_interval)
