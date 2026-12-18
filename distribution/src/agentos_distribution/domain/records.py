"""Append-only records. They hold identifiers, outcomes and sizes, never payloads or secrets."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from agentos_distribution.domain.channels import EvidenceKind, SetupStatus


class Outcome(StrEnum):
    ALLOWED = "allowed"
    DENIED = "denied"
    FAILED = "failed"


class ActorType(StrEnum):
    CREDENTIAL = "credential"
    USER = "user"
    SERVICE = "service"
    SYSTEM = "system"


@dataclass(frozen=True, slots=True)
class AuditRecord:
    id: UUID
    tenant_id: UUID
    occurred_at: datetime
    actor_type: ActorType
    actor_id: UUID | None
    action: str
    outcome: Outcome
    reason: str | None = None
    agent_id: UUID | None = None
    agent_version: int | None = None
    channel_id: UUID | None = None
    credential_id: UUID | None = None
    run_id: str | None = None
    correlation_id: str | None = None
    duration_ms: int | None = None
    input_bytes: int | None = None
    output_bytes: int | None = None
    result_count: int | None = None


@dataclass(frozen=True, slots=True)
class EvidenceRecord:
    id: UUID
    tenant_id: UUID
    channel_id: UUID
    kind: EvidenceKind
    passed: bool
    reason: str | None
    status_before: SetupStatus
    status_after: SetupStatus
    recorded_by: UUID | None
    recorded_at: datetime
    details: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True, slots=True)
class InvocationRecord:
    id: UUID
    tenant_id: UUID
    run_id: str
    agent_id: UUID
    agent_version: int
    actor_type: ActorType
    actor_id: UUID
    channel_id: UUID | None
    created_at: datetime
