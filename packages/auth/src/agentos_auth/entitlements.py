import logging
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

import httpx
from agentos_service_kit import ApiError

from agentos_auth.service_tokens import ServiceTokenProvider

Status = Literal["active", "none", "expired", "suspended", "revoked"]
_log = logging.getLogger("agentos.entitlements")


@dataclass(frozen=True, slots=True)
class EntitlementDecision:
    status: Status

    @property
    def active(self) -> bool:
        return self.status == "active"


class EntitlementClient:
    """Asks licensing for a tenant's current grant. Every failure denies (fail closed)."""

    def __init__(
        self, licensing_url: str, tokens: ServiceTokenProvider, http: httpx.AsyncClient
    ) -> None:
        self._base = f"{licensing_url.rstrip('/')}/internal/v1/entitlements"
        self._tokens = tokens
        self._http = http

    async def decision(self, tenant_id: UUID, entitlement: str) -> EntitlementDecision:
        response = await self._http.get(
            f"{self._base}/{tenant_id}/{entitlement}",
            headers=await self._tokens.headers(),
            timeout=2.0,
        )
        response.raise_for_status()
        status = response.json().get("status")
        if status not in ("active", "none", "expired", "suspended", "revoked"):
            raise ValueError("unexpected entitlement status")
        return EntitlementDecision(status=status)

    async def require(self, tenant_id: UUID, entitlement: str) -> None:
        try:
            decision = await self.decision(tenant_id, entitlement)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            _log.warning(
                "entitlement check failed",
                extra={"fields": {"entitlement": entitlement, "error_type": type(exc).__name__}},
            )
            raise ApiError(
                503, "dependency_unavailable", "Licensing is unavailable; access is denied."
            ) from exc
        if not decision.active:
            raise ApiError(
                403, "module_not_licensed", f"This workspace has no active {entitlement} license."
            )
