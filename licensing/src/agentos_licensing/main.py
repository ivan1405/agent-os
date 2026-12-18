from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from typing import Any

import httpx
from agentos_auth import Auth, ModuleManifest, TokenVerifier
from agentos_messaging import JetStreamBroker, Publisher
from agentos_service_kit import (
    CorrelationIdMiddleware,
    ReadinessCheck,
    health_router,
    install_error_handlers,
)
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import create_async_engine

from agentos_licensing import SERVICE_ID
from agentos_licensing.adapters.catalog import Catalog
from agentos_licensing.adapters.cursors import Cursors
from agentos_licensing.adapters.store import LicensingStore
from agentos_licensing.api.routes import build_router
from agentos_licensing.application.service import LicensingService, utcnow
from agentos_licensing.background import BackgroundJobs, PublisherFactory
from agentos_licensing.config import Settings


def build_app(
    auth: Auth,
    catalog: Catalog,
    checks: Mapping[str, ReadinessCheck],
    lifespan: Any = None,
) -> FastAPI:
    app = FastAPI(
        title="Agent OS Licensing",
        version="1.0.0",
        summary="Plans, tenant module grants, entitlement decisions and the license audit.",
        docs_url=None,
        redoc_url=None,
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    app.include_router(health_router(checks))
    app.include_router(build_router(auth, catalog))
    return app


def broker_factory(settings: Settings) -> PublisherFactory:
    async def connect() -> Publisher:
        return await JetStreamBroker.connect(
            settings.nats_url,
            service_id=SERVICE_ID,
            user=SERVICE_ID,
            password=settings.broker_password(),
        )

    return connect


def create_app(
    settings: Settings | None = None,
    *,
    connect: PublisherFactory | None = None,
    http: httpx.AsyncClient | None = None,
    clock: Callable[[], datetime] = utcnow,
) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = create_async_engine(
        settings.database_url, pool_pre_ping=True, pool_size=5, max_overflow=5
    )
    store = LicensingStore(engine)
    catalog = Catalog.load(settings.catalog_path)
    service = LicensingService(
        store,
        catalog,
        Cursors.from_secret(settings.service_secret()),
        clock,
    )
    jobs = BackgroundJobs(
        engine,
        service,
        connect or broker_factory(settings),
        expiry_interval_seconds=settings.expiry_interval_seconds,
    )
    client = http or httpx.AsyncClient()
    verifier = TokenVerifier(f"{settings.identity_url}/internal/v1/jwks", client)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        jobs.start()
        try:
            yield
        finally:
            await jobs.stop()
            if http is None:
                await client.aclose()
            await engine.dispose()

    app = build_app(
        Auth(verifier, ModuleManifest.load(settings.manifest_path)),
        catalog,
        {"database": store.ping, "broker": jobs.check_broker},
        lifespan,
    )
    app.state.service = service
    app.state.jobs = jobs
    return app


def contract_app(manifest_path: Path) -> FastAPI:
    """The app without runtime dependencies, used only to render the OpenAPI contract."""
    unused = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(503)))
    auth = Auth(
        TokenVerifier("http://identity.local/internal/v1/jwks", unused),
        ModuleManifest.load(manifest_path),
    )
    return build_app(auth, Catalog(()), {})
