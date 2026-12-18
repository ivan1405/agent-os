"""Ports to Core (approval requirements) and licensing. Every failure denies (fail closed)."""

import logging
from collections.abc import Mapping
from uuid import UUID

import httpx
from agentos_auth import EntitlementClient

from agentos_governance.application.ports import HeaderProvider, PortUnavailableError
from agentos_governance.domain.model import GovernedAction

_log = logging.getLogger("agentos.governance.requirements")
_KNOWN = {action.value for action in GovernedAction}


class IdentityApprovalRequirements:
    """Reads the proposed Core setting `GET /internal/v1/tenants/{id}/approval-requirements`."""

    source = "identity"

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

    async def required_actions(self, tenant_id: UUID) -> frozenset[GovernedAction]:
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
            raise PortUnavailableError("identity") from exc
        return frozenset(GovernedAction(item) for item in actions if item in _KNOWN)


class StaticApprovalRequirements:
    """Local stand-in for the Core setting until identity serves it. Development only."""

    source = "static"

    def __init__(self, required: Mapping[UUID, frozenset[GovernedAction]]) -> None:
        self._required = dict(required)

    async def required_actions(self, tenant_id: UUID) -> frozenset[GovernedAction]:
        return self._required.get(tenant_id, frozenset())


class EntitlementGovernanceLicense:
    def __init__(self, client: EntitlementClient, entitlement: str = "governance") -> None:
        self._client = client
        self._entitlement = entitlement

    async def active(self, tenant_id: UUID) -> bool:
        try:
            decision = await self._client.decision(tenant_id, self._entitlement)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            _log.warning(
                "licensing unavailable", extra={"fields": {"error_type": type(exc).__name__}}
            )
            raise PortUnavailableError("licensing") from exc
        return decision.active
