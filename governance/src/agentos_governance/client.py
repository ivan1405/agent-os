"""Caller-side approval gate for protected actions.

Reference implementation of the algorithm in contracts/http/governance/v1/openapi.yaml for
runtime, distribution and marketplace (proposed for packages/auth). Every failure denies, but only
when the tenant's Core setting requires approval; other tenants never depend on governance.
"""

from dataclasses import dataclass
from uuid import UUID

import httpx

from agentos_governance.application.ports import (
    ApprovalRequirements,
    HeaderProvider,
    PortUnavailableError,
)
from agentos_governance.domain.model import GENERAL_SCOPE, GovernedAction


@dataclass(frozen=True, slots=True)
class GateResult:
    allowed: bool
    status: int
    reason: str
    approval_id: UUID | None = None


class ApprovalGate:
    def __init__(
        self,
        requirements: ApprovalRequirements,
        governance_url: str,
        tokens: HeaderProvider,
        http: httpx.AsyncClient,
        timeout: float = 2.0,
    ) -> None:
        self._requirements = requirements
        self._url = f"{governance_url.rstrip('/')}/internal/v1/decisions"
        self._tokens = tokens
        self._http = http
        self._timeout = timeout

    async def check(
        self,
        *,
        tenant_id: UUID,
        agent_id: UUID,
        agent_version: int,
        action: GovernedAction,
        scope: str = GENERAL_SCOPE,
        digest: str | None = None,
        approval_id: UUID | None = None,
    ) -> GateResult:
        try:
            required = action in await self._requirements.required_actions(tenant_id)
        except PortUnavailableError:
            return GateResult(False, 503, "core_unavailable")
        if not required:
            return GateResult(True, 200, "not_required")
        query = {
            "tenant_id": str(tenant_id),
            "agent_id": str(agent_id),
            "agent_version": agent_version,
            "action": action.value,
            "scope": scope,
            "digest": digest,
            "approval_id": str(approval_id) if approval_id else None,
        }
        try:
            response = await self._http.post(
                self._url, json=query, headers=await self._tokens.headers(), timeout=self._timeout
            )
            body = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError, KeyError):
            body = None
        if not isinstance(body, dict):
            return GateResult(False, 503, "governance_unavailable")
        approved = body.get("approval_id")
        held = UUID(approved) if isinstance(approved, str) else None
        if body.get("allowed") is True:
            return GateResult(True, 200, str(body.get("reason")), held)
        return GateResult(False, 403, str(body.get("reason", "denied")), held)
