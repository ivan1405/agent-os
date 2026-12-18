import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from importlib.metadata import version

import httpx
from agentos_auth import (
    Auth,
    EntitlementClient,
    ModuleManifest,
    ServiceTokenProvider,
    TokenVerifier,
)
from agentos_service_kit import (
    CorrelationIdMiddleware,
    ReadinessCheck,
    configure_logging,
    health_router,
    install_error_handlers,
)
from agentos_service_kit.errors import error_body
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from agentos_distribution.adapters.db import Store
from agentos_distribution.adapters.events import ApprovalConsumer
from agentos_distribution.adapters.http_clients import (
    ApprovalRequirementsClient,
    GovernanceClient,
    LicensingEntitlements,
    RegistryClient,
    RuntimeClient,
)
from agentos_distribution.adapters.mcp_probe import McpConnectionProbe
from agentos_distribution.api.mcp import mount_mcp
from agentos_distribution.api.routes import build_router
from agentos_distribution.application.approval_gate import ApprovalGate
from agentos_distribution.application.channel_service import ChannelService
from agentos_distribution.application.cursors import CursorCodec
from agentos_distribution.application.errors import DistributionError
from agentos_distribution.application.mcp_service import Clock, McpService, utcnow
from agentos_distribution.settings import Settings

VERSION = version("agentos-distribution")


async def _distribution_error(_: Request, exc: Exception) -> JSONResponse:
    assert isinstance(exc, DistributionError)
    return JSONResponse(error_body(exc.code, exc.message, exc.details), status_code=exc.status)


def create_app(settings: Settings | None = None, *, clock: Clock = utcnow) -> FastAPI:
    settings = settings or Settings.from_env()
    configure_logging(settings.module_id, settings.log_level)
    manifest = ModuleManifest.load(settings.manifest_path)
    service_secret = settings.service_secret()
    http = httpx.AsyncClient(timeout=5.0)
    tokens = ServiceTokenProvider(settings.identity_url, settings.module_id, service_secret, http)
    verifier = TokenVerifier(f"{settings.identity_url.rstrip('/')}/internal/v1/jwks", http)
    entitlement_client = EntitlementClient(settings.licensing_url, tokens, http)
    auth = Auth(verifier, manifest, entitlement_client)
    store = Store.connect(settings.resolved_database_url())
    registry = RegistryClient(settings.registry_url, tokens, http)
    gate = ApprovalGate(
        ApprovalRequirementsClient(settings.identity_url, tokens, http),
        GovernanceClient(settings.governance_url, tokens, http),
    )
    mcp_service = McpService(
        store=store,
        registry=registry,
        gate=gate,
        runtime=RuntimeClient(settings.runtime_url, tokens, http),
        entitlements=LicensingEntitlements(entitlement_client, manifest.entitlement or manifest.id),
        verifier=verifier,
        manifest=manifest,
        settings=settings,
        clock=clock,
    )
    channels = ChannelService(
        store=store,
        registry=registry,
        gate=gate,
        probe=McpConnectionProbe(),
        settings=settings,
        cursors=CursorCodec(service_secret),
        clock=clock,
    )
    consumer = (
        ApprovalConsumer(settings, channels.on_approval_decided)
        if settings.events_enabled
        else None
    )
    checks: dict[str, ReadinessCheck] = {"database": store.check}
    if consumer is not None:
        checks["broker"] = consumer.check

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        stop = asyncio.Event()
        tasks = [asyncio.create_task(consumer.run(stop))] if consumer is not None else []
        try:
            async with mcp_server.session_manager.run():
                yield
        finally:
            stop.set()
            await asyncio.gather(*tasks, return_exceptions=True)
            await http.aclose()
            await store.close()

    app = FastAPI(title="Agent OS distribution", version=VERSION, lifespan=lifespan)
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    app.add_exception_handler(DistributionError, _distribution_error)
    app.include_router(health_router(checks))
    app.include_router(build_router(auth, channels, settings))
    mcp_server = mount_mcp(app, mcp_service, settings, VERSION)
    return app
