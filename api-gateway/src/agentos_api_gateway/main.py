from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from contextlib import asynccontextmanager
from http import HTTPStatus
from typing import Any

import httpx
from agentos_auth import (
    Auth,
    EntitlementClient,
    ModuleManifest,
    ServiceTokenProvider,
    TokenVerifier,
)
from agentos_service_kit import (
    ApiError,
    CorrelationIdMiddleware,
    health_router,
    install_error_handlers,
)
from fastapi import APIRouter, FastAPI, Request, Response

from agentos_api_gateway.capabilities import CapabilitiesService, LicensingClient, ReadinessProbe
from agentos_api_gateway.catalog import Catalog
from agentos_api_gateway.config import Settings
from agentos_api_gateway.gateway import CAPABILITIES_PATH, Gateway
from agentos_api_gateway.proxy import Proxy
from agentos_api_gateway.schemas import CapabilitiesOut, ErrorOut
from agentos_api_gateway.security import SecurityHeadersMiddleware

ReadinessCheck = Callable[[], Awaitable[None]]
FORWARDED_METHODS = ["GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"]


def errors(*statuses: int) -> dict[int | str, dict[str, Any]]:
    return {
        status: {"model": ErrorOut, "description": HTTPStatus(status).phrase} for status in statuses
    }


def build_router(gateway: Gateway, capabilities: CapabilitiesService) -> APIRouter:
    router = APIRouter()

    @router.get(
        CAPABILITIES_PATH,
        operation_id="getCapabilities",
        tags=["capabilities"],
        summary="What the signed-in user can see and do in the active tenant",
        description=(
            "Every catalog module with `available` (readiness), `licensed` (core, or an active "
            "grant) and the caller's effective `actions`, plus a reason code. The UI uses this "
            "only to show or hide features; services enforce every action themselves."
        ),
        response_model=CapabilitiesOut,
        responses=errors(401, 403),
    )
    async def read_capabilities(request: Request) -> CapabilitiesOut:
        principal = await gateway.auth.principal(request)
        if principal.kind != "user":
            raise ApiError(403, "forbidden", "Capabilities describe a signed-in user.")
        return await capabilities.for_principal(principal)

    @router.api_route("/{path:path}", methods=FORWARDED_METHODS, include_in_schema=False)
    async def forward(request: Request) -> Response:
        return await gateway.handle(request)

    return router


def build_app(
    gateway: Gateway,
    capabilities: CapabilitiesService,
    checks: Mapping[str, ReadinessCheck],
    lifespan: Any = None,
) -> FastAPI:
    app = FastAPI(
        title="Agent OS API gateway",
        version="0.1.0",
        description=(
            "The only published backend. Forwards catalog route prefixes unchanged to "
            "`http://<service.host>:<port>`, `/mcp` to distribution and other non-API paths to "
            "the frontend; never exposes `/internal`. Owns `GET /api/v1/me/capabilities`."
        ),
        docs_url=None,
        redoc_url=None,
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    install_error_handlers(app)
    app.add_middleware(SecurityHeadersMiddleware)
    app.add_middleware(CorrelationIdMiddleware)
    app.include_router(health_router(checks))
    app.include_router(build_router(gateway, capabilities))
    return app


def _live(http: httpx.AsyncClient, url: str) -> ReadinessCheck:
    async def check() -> None:
        response = await http.get(url, timeout=1.5)
        response.raise_for_status()

    return check


def readiness_checks(settings: Settings, http: httpx.AsyncClient) -> dict[str, ReadinessCheck]:
    return {
        "identity": _live(http, f"{settings.identity_url}/health/live"),
        "licensing": _live(http, f"{settings.licensing_url}/health/live"),
    }


def assemble(
    settings: Settings, catalog: Catalog, internal: httpx.AsyncClient, upstream: httpx.AsyncClient
) -> tuple[Gateway, CapabilitiesService]:
    tokens = ServiceTokenProvider(
        settings.identity_url, settings.module_id, settings.service_secret(), internal
    )
    verifier = TokenVerifier(f"{settings.identity_url}/internal/v1/jwks", internal)
    entitlements = EntitlementClient(settings.licensing_url, tokens, internal)
    manifest = ModuleManifest(id=settings.module_id, kind="core", entitlement=None, actions={})
    gateway = Gateway(
        settings,
        catalog,
        Auth(verifier, manifest, entitlements),
        entitlements,
        Proxy(upstream, settings.connect_timeout_seconds, settings.read_timeout_seconds),
    )
    capabilities = CapabilitiesService(
        catalog,
        ReadinessProbe(internal, settings.readiness_ttl_seconds),
        LicensingClient(settings.licensing_url, tokens, internal),
    )
    return gateway, capabilities


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    catalog = Catalog.load(settings.catalog_path)
    internal = httpx.AsyncClient(trust_env=False)
    upstream = httpx.AsyncClient(
        trust_env=False,
        follow_redirects=False,
        limits=httpx.Limits(max_connections=500, max_keepalive_connections=100),
    )
    gateway, capabilities = assemble(settings, catalog, internal, upstream)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await upstream.aclose()
            await internal.aclose()

    return build_app(gateway, capabilities, readiness_checks(settings, internal), lifespan)


def contract_app() -> FastAPI:
    """The app with inert dependencies, for rendering the OpenAPI contract."""

    class _Secretless(Settings):
        def service_secret(self) -> str:
            return "contract-only"

    client = httpx.AsyncClient()
    gateway, capabilities = assemble(_Secretless(), Catalog((), ()), client, client)
    return build_app(gateway, capabilities, {})
