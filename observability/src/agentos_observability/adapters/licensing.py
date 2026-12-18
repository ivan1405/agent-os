"""Per-tenant grant checks for background work. API routes use agentos_auth.Auth instead."""

from typing import Protocol
from uuid import UUID

import httpx
from agentos_auth import EntitlementClient


class LicensingUnavailableError(Exception):
    """Licensing gave no decision. Callers must not act for the tenant (fail closed)."""


class LicenseGate(Protocol):
    async def status(self, tenant_id: UUID) -> str:
        """'active', 'none', 'expired', 'suspended' or 'revoked'. Raises LicensingUnavailableError."""
        ...


class EntitlementGate:
    """Asks licensing on every call; the first release caches nothing (contracts/auth/README.md)."""

    def __init__(self, client: EntitlementClient, entitlement: str) -> None:
        self._client = client
        self._entitlement = entitlement

    async def status(self, tenant_id: UUID) -> str:
        try:
            decision = await self._client.decision(tenant_id, self._entitlement)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise LicensingUnavailableError(type(exc).__name__) from exc
        return decision.status
