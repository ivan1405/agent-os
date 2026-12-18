"""In-memory broker for unit tests. Integration tests must use JetStreamBroker against NATS."""

from agentos_messaging.envelope import EventEnvelope
from agentos_messaging.jetstream import DeadLetterHandler, EventHandler


class InMemoryBroker:
    """Same publish contract as JetStreamBroker; delivery is explicit via `deliver`."""

    def __init__(self) -> None:
        self.published: list[EventEnvelope] = []
        self._ids: set[str] = set()

    async def publish(self, envelope: EventEnvelope) -> bool:
        key = str(envelope.id)
        if key in self._ids:
            return False
        self._ids.add(key)
        self.published.append(envelope)
        return True

    async def deliver(
        self,
        ref: str,
        handler: EventHandler,
        *,
        max_deliver: int = 5,
        on_dead_letter: DeadLetterHandler | None = None,
        times: int = 1,
    ) -> None:
        """Deliver every published `ref` event `times` times (use 2+ to exercise idempotency).

        A failing handler is retried up to `max_deliver` attempts, then dead-lettered.
        """
        for envelope in [item for item in self.published if item.ref == ref]:
            for _ in range(times):
                for attempt in range(1, max_deliver + 1):
                    try:
                        await handler(envelope)
                        break
                    except Exception as exc:
                        if attempt == max_deliver:
                            if on_dead_letter is not None:
                                await on_dead_letter(envelope, exc)
                            break
