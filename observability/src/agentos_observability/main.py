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
    ReadinessCheck,
    health_router,
    install_error_handlers,
)
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from agentos_observability.adapters.cursor import CursorCodec
from agentos_observability.api.container import Container
from agentos_observability.api.routes import router
from agentos_observability.settings import MODULE_ID, Settings


def create_engine(settings: Settings) -> AsyncEngine:
    return create_async_engine(settings.database_url(), pool_pre_ping=True, pool_size=5)


def database_check(engine: AsyncEngine) -> ReadinessCheck:
    async def check() -> None:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    return check


def service_check(http: httpx.AsyncClient, base_url: str) -> ReadinessCheck:
    async def check() -> None:
        response = await http.get(f"{base_url.rstrip('/')}/health/ready", timeout=1.5)
        response.raise_for_status()

    return check


def build_container(settings: Settings) -> Container:
    engine = create_engine(settings)
    http = httpx.AsyncClient()
    service_secret = settings.secret("service_secret")
    tokens = ServiceTokenProvider(settings.identity_url, MODULE_ID, service_secret, http)
    auth = Auth(
        TokenVerifier(f"{settings.identity_url.rstrip('/')}/internal/v1/jwks", http),
        ModuleManifest.load(settings.manifest_path),
        EntitlementClient(settings.licensing_url, tokens, http),
    )
    return Container(
        engine=engine,
        auth=auth,
        cursors=CursorCodec(service_secret, f"{MODULE_ID}.cursor.v1"),
        readiness={
            "database": database_check(engine),
            "identity": service_check(http, settings.identity_url),
            "licensing": service_check(http, settings.licensing_url),
        },
        max_window_days=settings.max_window_days,
        closers=[engine.dispose, http.aclose],
    )


def create_app(container: Container | None = None) -> FastAPI:
    """With no container the app builds one from the environment at startup."""
    checks: dict[str, ReadinessCheck] = dict(container.readiness) if container else {}

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        active = container or build_container(Settings.from_env())
        checks.update(active.readiness)
        app.state.container = active
        try:
            yield
        finally:
            if container is None:
                for close in active.closers:
                    await close()

    app = FastAPI(
        title="Agent OS Observability",
        version="1.0.0",
        description=(
            "Session, run and usage projections: filters, trends, success rate and p95 latency "
            "with denominators, data freshness, telemetry coverage and drill-down to usage records."
        ),
        lifespan=lifespan,
        generate_unique_id_function=lambda route: route.name,
    )
    if container is not None:
        app.state.container = container
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    app.include_router(health_router(checks))
    app.include_router(router)
    return app
