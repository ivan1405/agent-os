"""Caller side of governance's decision algorithm (contracts/http/governance/v1/openapi.yaml).

Whether a tenant needs approval is a Core setting read from identity. Tenants without the
`agent.distribute` rule never depend on governance; for tenants with it every failure denies.
Decisions are never cached.
"""

from dataclasses import dataclass
from uuid import UUID

from agentos_distribution.application.errors import unavailable
from agentos_distribution.application.ports import (
    ApprovalRequirements,
    DependencyUnavailableError,
    Governance,
)

DISTRIBUTE = "agent.distribute"
MCP_SCOPE = "mcp"
_DENIALS = frozenset(
    {
        "governance_unlicensed",
        "approval_missing",
        "approval_pending",
        "approval_rejected",
        "approval_revoked",
        "approval_not_for_version",
        "digest_mismatch",
        "evaluation_missing",
        "evaluation_failed",
    }
)


@dataclass(frozen=True, slots=True)
class GateResult:
    allowed: bool
    required: bool
    reason: str


class ApprovalGate:
    def __init__(self, requirements: ApprovalRequirements, governance: Governance) -> None:
        self._requirements = requirements
        self._governance = governance

    async def required(self, tenant_id: UUID) -> bool:
        try:
            actions = await self._requirements.required_actions(tenant_id)
        except DependencyUnavailableError as exc:
            raise unavailable(exc.dependency) from exc
        return DISTRIBUTE in actions

    async def check(
        self,
        tenant_id: UUID,
        agent_id: UUID,
        agent_version: int,
        *,
        scope: str,
        digest: str,
        required: bool | None = None,
    ) -> GateResult:
        """Pass `required` to reuse one requirements lookup for several versions of a request."""
        if required is None:
            required = await self.required(tenant_id)
        if not required:
            return GateResult(allowed=True, required=False, reason="not_required")
        try:
            decision = await self._governance.decide(
                tenant_id, agent_id, agent_version, action=DISTRIBUTE, scope=scope, digest=digest
            )
        except DependencyUnavailableError as exc:
            raise unavailable(exc.dependency) from exc
        if decision.allowed:
            return GateResult(allowed=True, required=True, reason="approved")
        reason = decision.reason if decision.reason in _DENIALS else "approval_denied"
        return GateResult(allowed=False, required=True, reason=reason)
