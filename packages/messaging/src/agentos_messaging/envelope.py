import re
from datetime import UTC, datetime
from typing import Annotated, Any, Self
from uuid import UUID, uuid4

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints

STREAM = "EVENTS"
_REF = re.compile(r"^([a-z][a-z0-9_]*(?:\.[a-z][a-z0-9_]*)+)\.v([0-9]+)$")

EventType = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]*(\.[a-z][a-z0-9_]*)+$")]
ModuleId = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]*$")]


def parse_event_ref(ref: str) -> tuple[str, int]:
    """Split 'usage.recorded.v1' into ('usage.recorded', 1)."""
    match = _REF.match(ref)
    if not match:
        raise ValueError(f"invalid event reference {ref!r}; expected <type>.v<major>")
    return match.group(1), int(match.group(2))


def subject_for(ref: str) -> str:
    parse_event_ref(ref)
    return f"events.{ref}"


def durable_name(service_id: str, ref: str) -> str:
    """One durable pull consumer per consuming module and event type."""
    parse_event_ref(ref)
    return f"{service_id}__{ref.replace('.', '_')}"


class EventEnvelope(BaseModel):
    """contracts/events/envelope/v1. Payloads carry identifiers and metrics, never content."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    id: UUID = Field(default_factory=uuid4)
    type: EventType
    version: Annotated[int, Field(ge=1)]
    occurred_at: AwareDatetime
    producer: ModuleId
    tenant_id: UUID
    correlation_id: Annotated[str | None, StringConstraints(max_length=64)] = None
    causation_id: UUID | None = None
    data: dict[str, Any]

    @classmethod
    def new(
        cls,
        ref: str,
        *,
        producer: str,
        tenant_id: UUID,
        data: dict[str, Any],
        correlation_id: str | None = None,
        causation_id: UUID | None = None,
        occurred_at: datetime | None = None,
        event_id: UUID | None = None,
    ) -> Self:
        event_type, version = parse_event_ref(ref)
        return cls(
            id=event_id or uuid4(),
            type=event_type,
            version=version,
            occurred_at=occurred_at or datetime.now(UTC),
            producer=producer,
            tenant_id=tenant_id,
            correlation_id=correlation_id,
            causation_id=causation_id,
            data=data,
        )

    @property
    def ref(self) -> str:
        return f"{self.type}.v{self.version}"

    @property
    def subject(self) -> str:
        return f"events.{self.ref}"

    def encode(self) -> bytes:
        return self.model_dump_json().encode()

    @classmethod
    def decode(cls, raw: bytes) -> Self:
        return cls.model_validate_json(raw)
