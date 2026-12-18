"""Boundaries runtime depends on. Adapters translate HTTP into these types."""

from dataclasses import dataclass
from typing import Any, Literal, Protocol
from uuid import UUID

from agentos_runtime.domain.definition import PublishedVersion
from agentos_runtime.domain.pricing import Tokens
from agentos_runtime.domain.runs import ErrorCode

DenyReason = Literal[
    "access_denied",
    "version_withdrawn",
    "version_not_published",
    "approval_required",
    "approval_unavailable",
]


class DependencyUnavailable(Exception):
    def __init__(self, dependency: str) -> None:
        super().__init__(f"{dependency} unavailable")
        self.dependency = dependency


class LaunchDenied(Exception):
    def __init__(self, reason: DenyReason) -> None:
        super().__init__(reason)
        self.reason = reason


class AgentNotFound(Exception):
    """Unknown agent or version, or one that belongs to another tenant."""


@dataclass(frozen=True, slots=True)
class Actor:
    """Who launches: a user (directly or through a service acting on their behalf)."""

    user_id: UUID
    role: str
    service_id: str | None = None


class Registry(Protocol):
    async def launch(
        self, tenant_id: UUID, agent_id: UUID, version: int, actor: Actor
    ) -> PublishedVersion:
        """Access check plus immutable snapshot. Raises LaunchDenied, AgentNotFound,
        DependencyUnavailable."""
        ...


@dataclass(frozen=True, slots=True)
class Approval:
    decision: Literal["approved", "pending", "rejected", "revoked", "none"]
    agent_version: int | None
    digest: str | None


class Governance(Protocol):
    async def approval(
        self, tenant_id: UUID, agent_id: UUID, version: int, digest: str
    ) -> Approval: ...


class Licensing(Protocol):
    async def active(self, tenant_id: UUID, entitlement: str) -> bool:
        """Raises DependencyUnavailable when licensing cannot answer."""
        ...


@dataclass(frozen=True, slots=True)
class ToolCall:
    call_id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True, slots=True)
class ModelCall:
    tenant_id: UUID
    request_id: str
    provider: str
    model: str
    instructions: str
    messages: list[dict[str, Any]]
    tools: list[dict[str, Any]]
    max_output_tokens: int
    timeout_ms: int


@dataclass(frozen=True, slots=True)
class ModelResult:
    provider: str
    model: str
    simulated: bool
    text: str | None
    tool_calls: list[ToolCall]
    stop_reason: str
    tokens: Tokens | None
    latency_ms: int


class ModelFailure(Exception):
    """`processed` is False only when the provider certainly did not process the request."""

    def __init__(self, code: ErrorCode, *, processed: bool | None, retryable: bool) -> None:
        super().__init__(code.value)
        self.code = code
        self.processed = processed
        self.retryable = retryable and processed is False


class ModelGateway(Protocol):
    async def complete(self, call: ModelCall) -> ModelResult: ...
