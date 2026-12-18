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
]


class DependencyUnavailable(Exception):
    def __init__(self, dependency: str) -> None:
        super().__init__(f"{dependency} unavailable")
        self.dependency = dependency


class LaunchDenied(Exception):
    """`detail` carries governance's decision reason when approval is missing."""

    def __init__(self, reason: DenyReason, detail: str | None = None) -> None:
        super().__init__(reason)
        self.reason = reason
        self.detail = detail


class AgentNotFound(Exception):
    """Unknown agent or version, or one that belongs to another tenant."""


@dataclass(frozen=True, slots=True)
class Actor:
    """Who launches: a user (directly or through a service acting on their behalf), or a service
    acting on its own (`user_id` None, for example evaluations)."""

    user_id: UUID | None
    role: str
    service_id: str | None = None


class Registry(Protocol):
    async def launch(
        self, tenant_id: UUID, agent_id: UUID, version: int, actor: Actor
    ) -> PublishedVersion:
        """Access check plus immutable snapshot. Raises LaunchDenied, AgentNotFound,
        DependencyUnavailable."""
        ...


class ApprovalRequirements(Protocol):
    async def required_actions(self, tenant_id: UUID) -> frozenset[str]:
        """Core's governed actions for the tenant. Raises DependencyUnavailable."""
        ...


@dataclass(frozen=True, slots=True)
class Decision:
    allowed: bool
    reason: str


class Governance(Protocol):
    async def decide(
        self, tenant_id: UUID, agent_id: UUID, version: int, *, action: str, digest: str
    ) -> Decision:
        """Raises DependencyUnavailable on any error or non-200 answer."""
        ...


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
