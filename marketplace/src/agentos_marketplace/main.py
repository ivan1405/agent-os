from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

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
    configure_logging,
    health_router,
    install_error_handlers,
)
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from agentos_marketplace.adapters.approvals import (
    ApprovalRequirements,
    GovernanceApprovalGate,
    IdentityApprovalRequirements,
    StaticApprovalRequirements,
)
from agentos_marketplace.adapters.registry_client import RegistryClient
from agentos_marketplace.adapters.repository import SqlUnitOfWork
from agentos_marketplace.api.routes import marketplace_router
from agentos_marketplace.application.cursors import Cursors
from agentos_marketplace.application.service import MarketplaceService
from agentos_marketplace.config import MODULE_ID, Settings


def build_registry_client(settings: Settings, http: httpx.AsyncClient) -> RegistryClient:
    tokens = ServiceTokenProvider(settings.identity_url, MODULE_ID, settings.service_secret(), http)
    return RegistryClient(settings.registry_url, tokens, http)


def build_approval_gate(
    settings: Settings, tokens: ServiceTokenProvider, http: httpx.AsyncClient
) -> GovernanceApprovalGate:
    requirements: ApprovalRequirements
    if settings.approval_requirements == "static":
        requirements = StaticApprovalRequirements.from_json(settings.approval_static)
    else:
        requirements = IdentityApprovalRequirements(settings.identity_url, tokens, http)
    return GovernanceApprovalGate(requirements, settings.governance_url, tokens, http)


def create_app(
    settings: Settings | None = None,
    *,
    engine: AsyncEngine | None = None,
    http: httpx.AsyncClient | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    configure_logging(MODULE_ID, settings.log_level)
    http_client = http or httpx.AsyncClient()
    database = engine or create_async_engine(settings.database_url(), pool_pre_ping=True)
    tokens = ServiceTokenProvider(
        settings.identity_url, MODULE_ID, settings.service_secret(), http_client
    )
    registry = RegistryClient(settings.registry_url, tokens, http_client)
    auth = Auth(
        TokenVerifier(settings.jwks_url, http_client),
        ModuleManifest.load(settings.manifest_path),
        EntitlementClient(settings.licensing_url, tokens, http_client),
    )
    service = MarketplaceService(
        SqlUnitOfWork(database),
        registry,
        Cursors(settings.cursor_key()),
        build_approval_gate(settings, tokens, http_client),
    )

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            if http is None:
                await http_client.aclose()
            if engine is None:
                await database.dispose()

    async def database_ready() -> None:
        async with database.connect() as conn:
            await conn.execute(text("SELECT 1"))

    app = FastAPI(
        title="Agent OS Marketplace",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if settings.env == "production" else "/docs",
        redoc_url=None,
    )
    app.state.service = service
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    app.include_router(health_router({"database": database_ready, "registry": registry.live}))
    app.include_router(marketplace_router(auth))
    return app
