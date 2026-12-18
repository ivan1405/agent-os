import asyncio
import logging
import time
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Protocol
from uuid import UUID

import httpx
from agentos_auth import Principal, ServiceTokenProvider

from agentos_api_gateway.catalog import Catalog, Module
from agentos_api_gateway.schemas import (
    CapabilitiesOut,
    ModuleCapabilityOut,
    PrincipalOut,
    ReasonCode,
)

_log = logging.getLogger("agentos.gateway")


class Readiness(Protocol):
    async def ready(self, module: Module) -> bool: ...


class Licenses(Protocol):
    async def statuses(self, tenant_id: UUID) -> dict[str, str] | None: ...


class ReadinessProbe:
    """Calls each module's readiness endpoint; answers are cached briefly so late starts show up."""

    def __init__(
        self,
        http: httpx.AsyncClient,
        ttl_seconds: float,
        timeout_seconds: float = 1.5,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._http = http
        self._ttl = ttl_seconds
        self._timeout = timeout_seconds
        self._clock = clock
        self._cache: dict[str, tuple[float, bool]] = {}

    async def ready(self, module: Module) -> bool:
        now = self._clock()
        cached = self._cache.get(module.id)
        if cached and now - cached[0] < self._ttl:
            return cached[1]
        try:
            response = await self._http.get(module.upstream + module.health, timeout=self._timeout)
            ready = response.status_code == 200
        except httpx.HTTPError:
            ready = False
        self._cache[module.id] = (now, ready)
        return ready


class LicensingClient:
    """All of one tenant's entitlement decisions in a single internal call."""

    def __init__(
        self, licensing_url: str, tokens: ServiceTokenProvider, http: httpx.AsyncClient
    ) -> None:
        self._base = f"{licensing_url.rstrip('/')}/internal/v1/entitlements"
        self._tokens = tokens
        self._http = http

    async def statuses(self, tenant_id: UUID) -> dict[str, str] | None:
        try:
            response = await self._http.get(
                f"{self._base}/{tenant_id}", headers=await self._tokens.headers(), timeout=2.0
            )
            response.raise_for_status()
            entitlements = response.json()["entitlements"]
            return {str(name): str(item["status"]) for name, item in entitlements.items()}
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError) as exc:
            _log.warning(
                "licensing unavailable for capabilities",
                extra={"fields": {"error_type": type(exc).__name__}},
            )
            return None


class CapabilitiesService:
    def __init__(
        self,
        catalog: Catalog,
        readiness: Readiness,
        licenses: Licenses,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._catalog = catalog
        self._readiness = readiness
        self._licenses = licenses
        self._clock = clock

    async def for_principal(self, principal: Principal) -> CapabilitiesOut:
        modules = self._catalog.modules
        available = await asyncio.gather(*(self._readiness.ready(m) for m in modules))
        statuses: dict[str, str] | None = {}
        if principal.tenant_id is not None and any(m.entitlement for m in modules):
            statuses = await self._licenses.statuses(principal.tenant_id)
        items = [
            self._module(module, ready, principal, statuses)
            for module, ready in zip(modules, available, strict=True)
        ]
        return CapabilitiesOut(
            tenant_id=principal.tenant_id,
            principal=PrincipalOut(
                user_id=principal.user_id,
                role=principal.role,
                platform_operator=principal.platform_operator,
            ),
            generated_at=self._clock(),
            partial=statuses is None,
            modules=items,
        )

    @staticmethod
    def _module(
        module: Module, available: bool, principal: Principal, statuses: dict[str, str] | None
    ) -> ModuleCapabilityOut:
        if module.entitlement is None:
            licensed = True
        elif principal.tenant_id is None or statuses is None:
            licensed = False
        else:
            licensed = statuses.get(module.entitlement) == "active"
        permitted = [a for a in module.actions if principal.satisfies(a.min_role)]
        actions = [a.id for a in permitted if licensed or not a.licensed] if available else []
        reason: ReasonCode
        if not available:
            reason = "unavailable"
        elif not licensed:
            reason = "unlicensed"
        elif module.actions and not actions:
            reason = "forbidden"
        else:
            reason = "available"
        return ModuleCapabilityOut(
            id=module.id,
            kind="core" if module.kind == "core" else "optional",
            available=available,
            licensed=licensed,
            actions=actions,
            reason=reason,
        )
