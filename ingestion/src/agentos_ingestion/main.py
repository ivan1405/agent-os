"""FastAPI application factory."""

from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from dataclasses import dataclass, field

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
    read_secret,
)
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from agentos_ingestion.adapters.connection_secrets import ConnectionSecrets
from agentos_ingestion.api.routes import RouteContext, build_router
from agentos_ingestion.config import MODULE_ID, RootConfig, Settings, load_settings
from agentos_ingestion.connectors.oauth import OAuthProviders
from agentos_ingestion.domain.cursor import CursorCodec, derive_key


@dataclass
class Services:
    engine: AsyncEngine
    auth: Auth
    cursors: CursorCodec
    roots: Mapping[str, RootConfig]
    owned: list[httpx.AsyncClient] = field(default_factory=list)
    credentials: ConnectionSecrets | None = None
    providers: OAuthProviders | None = None


def build_auth(settings: Settings, service_secret: str, http: httpx.AsyncClient) -> Auth:
    identity = settings.identity_url.rstrip("/")
    tokens = ServiceTokenProvider(identity, MODULE_ID, service_secret, http)
    return Auth(
        TokenVerifier(f"{identity}/internal/v1/jwks", http),
        ModuleManifest.load(settings.manifest_path),
        EntitlementClient(settings.licensing_url, tokens, http),
    )


def build_services(settings: Settings) -> Services:
    secrets = settings.secrets_dir
    service_secret = read_secret(secrets / "service_secret")
    engine = create_async_engine(
        settings.database_url(read_secret(secrets / "db_password")),
        pool_pre_ping=True,
        hide_parameters=True,
    )
    http = httpx.AsyncClient()
    provider_http = httpx.AsyncClient(trust_env=False, timeout=20)
    return Services(
        engine=engine,
        auth=build_auth(settings, service_secret, http),
        cursors=CursorCodec(derive_key(service_secret, "ingestion-cursor-v1")),
        roots={root.name: root for root in settings.roots},
        owned=[http, provider_http],
        credentials=ConnectionSecrets(service_secret),
        providers=OAuthProviders(provider_http, settings.public_url, settings.oauth_clients),
    )


def create_app(settings: Settings | None = None, services: Services | None = None) -> FastAPI:
    settings = settings or load_settings()
    configure_logging(MODULE_ID, settings.log_level)
    services = services or build_services(settings)
    engine = services.engine

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        for client in services.owned:
            await client.aclose()
        await engine.dispose()

    async def database() -> None:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    app = FastAPI(title="Agent OS Ingestion", version="1.0.0", lifespan=lifespan)
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    app.include_router(health_router({"database": database}))
    app.include_router(
        build_router(
            RouteContext(
                engine,
                services.auth,
                services.cursors,
                services.roots,
                services.credentials,
                services.providers,
            )
        )
    )
    return app
