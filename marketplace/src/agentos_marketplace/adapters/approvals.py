"""Approval gate for `agent.list` (contracts/http/governance/v1, "Who decides that a tenant needs
approval"). Tenants without the Core rule never depend on governance; for tenants with it, every
failure denies. Logic follows governance's reference `ApprovalGate`; it is not imported."""

import json
import logging
from collections.abc import Mapping
from typing import Protocol
from uuid import UUID

import httpx

from agentos_marketplace.application.ports import GateResult

_log = logging.getLogger("agentos.marketplace.approvals")
LIST_ACTION = "agent.list"
GENERAL_SCOPE = "general"
GOVERNED_ACTIONS = frozenset({"agent.execute", "agent.distribute", "agent.list"})


class HeaderProvider(Protocol):
    async def headers(self) -> dict[str, str]: ...


class RequirementsUnavailable(Exception):
    """Core could not say whether the tenant requires approval."""


class ApprovalRequirements(Protocol):
    async def required_actions(self, tenant_id: UUID) -> frozenset[str]: ...


class IdentityApprovalRequirements:
    """`GET {identity}/internal/v1/tenants/{tenant_id}/approval-requirements`."""

    def __init__(
        self,
        identity_url: str,
        tokens: HeaderProvider,
        http: httpx.AsyncClient,
        timeout: float = 2.0,
    ) -> None:
        self._base = f"{identity_url.rstrip('/')}/internal/v1/tenants"
        self._tokens = tokens
        self._http = http
        self._timeout = timeout

    async def required_actions(self, tenant_id: UUID) -> frozenset[str]:
        try:
            response = await self._http.get(
                f"{self._base}/{tenant_id}/approval-requirements",
                headers=await self._tokens.headers(),
                timeout=self._timeout,
            )
            response.raise_for_status()
            actions = response.json()["required_actions"]
            if not isinstance(actions, list):
                raise TypeError("required_actions must be a list")
        except (httpx.HTTPError, ValueError, KeyError, TypeError) as exc:
            _log.warning(
                "approval requirements unavailable",
                extra={"fields": {"error_type": type(exc).__name__}},
            )
            raise RequirementsUnavailable("identity") from exc
        return frozenset(str(item) for item in actions if item in GOVERNED_ACTIONS)


class StaticApprovalRequirements:
    """Development stand-in until identity serves the setting
    (`AGENTOS_APPROVAL_REQUIREMENTS=static`, `AGENTOS_APPROVAL_STATIC={"<tenant>": ["agent.list"]}`)."""

    def __init__(self, required: Mapping[UUID, frozenset[str]]) -> None:
        self._required = dict(required)

    @classmethod
    def from_json(cls, document: str) -> "StaticApprovalRequirements":
        raw = json.loads(document or "{}")
        return cls({UUID(tenant): frozenset(actions) for tenant, actions in raw.items()})

    async def required_actions(self, tenant_id: UUID) -> frozenset[str]:
        return self._required.get(tenant_id, frozenset())


class GovernanceApprovalGate:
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

    async def check_listing(
        self, tenant_id: UUID, agent_id: UUID, agent_version: int, digest: str
    ) -> GateResult:
        try:
            required = LIST_ACTION in await self._requirements.required_actions(tenant_id)
        except RequirementsUnavailable:
            return GateResult(allowed=False, required=True, status=503, reason="core_unavailable")
        if not required:
            return GateResult(allowed=True, required=False, status=200, reason="not_required")
        query = {
            "tenant_id": str(tenant_id),
            "agent_id": str(agent_id),
            "agent_version": agent_version,
            "action": LIST_ACTION,
            "scope": GENERAL_SCOPE,
            "digest": digest,
            "approval_id": None,
        }
        try:
            response = await self._http.post(
                self._url, json=query, headers=await self._tokens.headers(), timeout=self._timeout
            )
            body = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError, KeyError):
            body = None
        if not isinstance(body, dict):
            _log.warning("governance unavailable; listing denied")
            return GateResult(False, True, 503, "governance_unavailable")
        if body.get("allowed") is True:
            return GateResult(True, True, 200, str(body.get("reason", "approved")))
        return GateResult(False, True, 403, str(body.get("reason", "denied")))
