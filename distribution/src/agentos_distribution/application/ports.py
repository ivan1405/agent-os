"""Ports to services distribution does not own. Adapters implement them over HTTP."""

from dataclasses import dataclass
from typing import Any, Literal, Protocol
from uuid import UUID

RunStatus = Literal["queued", "running", "succeeded", "failed", "cancelled", "timed_out"]
RunRole = Literal["viewer", "builder", "admin"]


class DependencyUnavailableError(Exception):
    """A required service did not answer as its contract says. Callers fail closed."""

    def __init__(self, dependency: str) -> None:
        super().__init__(f"{dependency} is unavailable")
        self.dependency = dependency


@dataclass(frozen=True, slots=True)
class AgentVersion:
    agent_id: UUID
    version: int
    name: str
    description: str
    digest: str
    status: str
    input_schema: dict[str, Any]


@dataclass(frozen=True, slots=True)
class OnBehalfOf:
    """The user a run is started for; registry and runtime check access as this user."""

    user_id: UUID
    role: RunRole


@dataclass(frozen=True, slots=True)
class RunRequest:
    tenant_id: UUID
    agent_id: UUID
    agent_version: int
    input: dict[str, Any]
    on_behalf_of: OnBehalfOf
    idempotency_key: UUID


@dataclass(frozen=True, slots=True)
class RunState:
    run_id: str
    agent_id: UUID
    agent_version: int
    status: RunStatus
    output: Any
    error_code: str | None


@dataclass(frozen=True, slots=True)
class ProbeResult:
    passed: bool
    reason: str | None
    tool_names: tuple[str, ...]
    agent_listed: bool
    duration_ms: int


@dataclass(frozen=True, slots=True)
class LaunchDecision:
    allowed: bool
    reason: str
    version: int | None
    digest: str | None


class Registry(Protocol):
    async def agent_version(
        self, tenant_id: UUID, agent_id: UUID, version: int
    ) -> AgentVersion | None: ...

    async def check_launch(
        self, tenant_id: UUID, on_behalf_of: OnBehalfOf, agent_id: UUID, version: int
    ) -> LaunchDecision:
        """Registry's access check for launching this exact version as that user."""
        ...


@dataclass(frozen=True, slots=True)
class GovernanceDecision:
    allowed: bool
    reason: str


class ApprovalRequirements(Protocol):
    async def required_actions(self, tenant_id: UUID) -> frozenset[str]:
        """Governed actions the tenant's Core setting requires approval for (identity)."""
        ...


class Governance(Protocol):
    async def decide(
        self,
        tenant_id: UUID,
        agent_id: UUID,
        agent_version: int,
        *,
        action: str,
        scope: str,
        digest: str,
    ) -> GovernanceDecision: ...


class Runtime(Protocol):
    async def start_run(self, request: RunRequest) -> RunState | None:
        """None when runtime does not find the agent version for that user."""
        ...

    async def run(self, tenant_id: UUID, run_id: str) -> RunState | None: ...


class Entitlements(Protocol):
    async def require(self, tenant_id: UUID) -> None:
        """Raises DistributionError when the tenant has no active distribution grant."""


class ConnectionProbe(Protocol):
    async def probe(
        self, url: str, token: str, agent_id: UUID, agent_version: int, *, public: bool = False
    ) -> ProbeResult: ...
