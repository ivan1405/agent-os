from dataclasses import dataclass

from agentos_auth import Auth, EntitlementClient
from agentos_service_kit import ApiError
from fastapi import Request, Response

from agentos_api_gateway.catalog import Catalog, Module, matches
from agentos_api_gateway.config import Settings
from agentos_api_gateway.proxy import Proxy
from agentos_api_gateway.security import check_csrf, check_path, is_internal, read_body

# Served by the gateway itself, so not a manifest route (identity owns the /api/v1/me prefix).
CAPABILITIES_PATH = "/api/v1/me/capabilities"


@dataclass(frozen=True, slots=True)
class Target:
    name: str
    base: str
    public: bool
    module: Module | None = None


class Gateway:
    """Resolves a public path to a catalog upstream, applies request hygiene and forwards it."""

    def __init__(
        self,
        settings: Settings,
        catalog: Catalog,
        auth: Auth,
        entitlements: EntitlementClient,
        proxy: Proxy,
    ) -> None:
        self.settings = settings
        self.catalog = catalog
        self.auth = auth
        self._entitlements = entitlements
        self._proxy = proxy

    def resolve(self, path: str) -> Target:
        if is_internal(path):
            raise ApiError(404, "not_found", "Not found.")
        if matches(path, CAPABILITIES_PATH):
            raise ApiError(405, "bad_request", "Method not allowed.")
        route = self.catalog.route(path)
        if route is not None:
            return Target(route.module.id, route.module.upstream, route.public, route.module)
        if matches(path, "/mcp"):
            distribution = self.catalog.module("distribution")
            base = distribution.upstream if distribution else self.settings.distribution_url
            return Target("distribution", base, public=True)
        if matches(path, "/api") or matches(path, "/health"):
            raise ApiError(404, "not_found", "No module serves this path.")
        if self.settings.frontend_url:
            return Target("frontend", self.settings.frontend_url, public=True)
        raise ApiError(404, "not_found", "Not found.")

    async def authorize(self, request: Request, target: Target) -> None:
        """Non-public routes need a valid token; fully licensed modules need an active grant.

        Services repeat both checks; licensing failures deny with 503 (fail closed).
        """
        if target.public:
            return
        principal = await self.auth.principal(request)
        module = target.module
        if (
            module is not None
            and module.gated
            and module.entitlement
            and principal.kind == "user"
            and principal.tenant_id is not None
        ):
            await self._entitlements.require(principal.tenant_id, module.entitlement)

    async def handle(self, request: Request) -> Response:
        check_path(request.scope)
        target = self.resolve(request.url.path)
        check_csrf(request, self.settings.allowed_origins)
        body = await read_body(request, self.settings.max_body_bytes)
        await self.authorize(request, target)
        return await self._proxy.forward(request, target.base, target.name, body)
