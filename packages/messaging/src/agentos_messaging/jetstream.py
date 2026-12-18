import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any, Protocol, Self

import nats
from nats.aio.msg import Msg
from nats.js.api import AckPolicy, ConsumerConfig, DeliverPolicy
from nats.js.errors import NotFoundError
from pydantic import ValidationError

from agentos_messaging.acl import inbox_prefix
from agentos_messaging.envelope import STREAM, EventEnvelope, durable_name, subject_for

_log = logging.getLogger("agentos.messaging")

EventHandler = Callable[[EventEnvelope], Awaitable[None]]
DeadLetterHandler = Callable[[EventEnvelope, BaseException], Awaitable[None]]


class Publisher(Protocol):
    async def publish(self, envelope: EventEnvelope) -> bool: ...


class JetStreamBroker:
    """Publishes envelopes with broker deduplication and runs durable pull consumers.

    Handlers must be idempotent: delivery is at least once. A handler failure is retried with
    backoff up to `max_deliver` attempts, then passed to `on_dead_letter` and terminated.
    """

    def __init__(self, connection: Any, service_id: str) -> None:
        self._nc = connection
        self._js = connection.jetstream()
        self._service_id = service_id

    @classmethod
    async def connect(
        cls, url: str, *, service_id: str, user: str, password: str, connect_timeout: float = 5.0
    ) -> Self:
        connection = await nats.connect(
            servers=[url],
            user=user,
            password=password,
            name=service_id,
            inbox_prefix=inbox_prefix(service_id),
            connect_timeout=connect_timeout,
            max_reconnect_attempts=-1,
            reconnect_time_wait=1,
        )
        return cls(connection, service_id)

    @property
    def connected(self) -> bool:
        return bool(self._nc.is_connected)

    async def check(self) -> None:
        if not self.connected:
            raise ConnectionError("broker disconnected")
        await self._nc.flush(timeout=1)

    async def publish(self, envelope: EventEnvelope) -> bool:
        """Returns False when the broker already holds an event with this id."""
        ack = await self._js.publish(
            envelope.subject,
            envelope.encode(),
            stream=STREAM,
            headers={"Nats-Msg-Id": str(envelope.id)},
            timeout=5,
        )
        return not ack.duplicate

    async def consume(
        self,
        ref: str,
        handler: EventHandler,
        *,
        stop: asyncio.Event,
        max_deliver: int = 5,
        ack_wait_seconds: float = 30.0,
        batch: int = 10,
        on_dead_letter: DeadLetterHandler | None = None,
        retry_base_seconds: float = 1.0,
    ) -> None:
        durable = durable_name(self._service_id, ref)
        config = ConsumerConfig(
            name=durable,
            durable_name=durable,
            filter_subject=subject_for(ref),
            ack_policy=AckPolicy.EXPLICIT,
            deliver_policy=DeliverPolicy.ALL,
            max_deliver=max_deliver,
            ack_wait=ack_wait_seconds,
        )
        await self._js.add_consumer(STREAM, config)
        subscription = await self._js.pull_subscribe_bind(
            durable=durable,
            stream=STREAM,
            inbox_prefix=f"{inbox_prefix(self._service_id)}.".encode(),
        )
        while not stop.is_set():
            try:
                messages = await subscription.fetch(batch, timeout=1.0)
            except (TimeoutError, nats.errors.TimeoutError):
                continue
            except NotFoundError:
                _log.error("consumer missing", extra={"fields": {"consumer": durable}})
                await asyncio.sleep(1)
                continue
            for message in messages:
                await self._handle(
                    message, handler, max_deliver, on_dead_letter, retry_base_seconds
                )
        await subscription.unsubscribe()

    async def _handle(
        self,
        message: Msg,
        handler: EventHandler,
        max_deliver: int,
        on_dead_letter: DeadLetterHandler | None,
        retry_base_seconds: float,
    ) -> None:
        try:
            envelope = EventEnvelope.decode(message.data)
        except ValidationError:
            _log.error("discarding malformed event", extra={"fields": {"subject": message.subject}})
            await message.term()
            return
        attempt = message.metadata.num_delivered
        fields = {"event_id": str(envelope.id), "event": envelope.ref, "attempt": attempt}
        try:
            await handler(envelope)
        except Exception as exc:
            if attempt >= max_deliver:
                _log.error("event dead-lettered", exc_info=exc, extra={"fields": fields})
                if on_dead_letter is not None:
                    await on_dead_letter(envelope, exc)
                await message.term()
                return
            _log.warning("event handler failed; retrying", extra={"fields": fields})
            await message.nak(delay=min(retry_base_seconds * 2 ** (attempt - 1), 30.0))
            return
        await message.ack()

    async def close(self) -> None:
        if not self._nc.is_closed:
            await self._nc.drain()
