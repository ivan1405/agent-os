from uuid import UUID

from agentos_messaging import EventEnvelope
from agentos_messaging.testing import InMemoryBroker

TENANT = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")


def _event(ref: str = "usage.recorded.v1") -> EventEnvelope:
    return EventEnvelope.new(ref, producer="runtime", tenant_id=TENANT, data={"usage_id": "u1"})


async def test_duplicate_publish_is_ignored_and_delivery_filters_by_ref() -> None:
    broker = InMemoryBroker()
    usage, run = _event(), _event("run.completed.v1")
    assert await broker.publish(usage) is True
    assert await broker.publish(usage) is False
    await broker.publish(run)
    seen: list[str] = []

    async def handle(envelope: EventEnvelope) -> None:
        seen.append(envelope.ref)

    await broker.deliver("usage.recorded.v1", handle, times=2)
    assert seen == ["usage.recorded.v1", "usage.recorded.v1"]


async def test_failing_handler_is_retried_then_dead_lettered() -> None:
    broker = InMemoryBroker()
    event = _event()
    await broker.publish(event)
    attempts: list[int] = []
    dead: list[str] = []

    async def handle(envelope: EventEnvelope) -> None:
        attempts.append(1)
        raise ValueError("rate missing")

    async def dead_letter(envelope: EventEnvelope, exc: BaseException) -> None:
        dead.append(str(exc))

    await broker.deliver("usage.recorded.v1", handle, max_deliver=3, on_dead_letter=dead_letter)
    assert (len(attempts), dead) == (3, ["rate missing"])
