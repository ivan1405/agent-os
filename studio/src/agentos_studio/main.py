from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass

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
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from agentos_studio.adapters.registry import HttpRegistry
from agentos_studio.adapters.store import DraftStore
from agentos_studio.api.routes import Services, build_router
from agentos_studio.application.cursors import CursorCodec
from agentos_studio.application.drafts import DraftService
from agentos_studio.application.ports import Registry
from agentos_studio.config import MODULE_ID, Settings
from agentos_studio.domain.definition import Catalog


@dataclass(frozen=True, slots=True)
class Wiring:
    """Everything the API needs; tests replace the registry adapter with a fake."""

    settings: Settings
    http: httpx.AsyncClient
    engine: AsyncEngine
    tokens: ServiceTokenProvider
    entitlements: EntitlementClient
    registry: Registry
    secret: str


def wire(
    settings: Settings,
    *,
    http: httpx.AsyncClient | None = None,
    engine: AsyncEngine | None = None,
    registry: Registry | None = None,
) -> Wiring:
    client = http or httpx.AsyncClient()
    secret = read_secret(settings.secrets_dir / "service_secret")
    tokens = ServiceTokenProvider(settings.identity_url.rstrip("/"), MODULE_ID, secret, client)
    return Wiring(
        settings=settings,
        http=client,
        engine=engine or create_async_engine(settings.database(), pool_pre_ping=True),
        tokens=tokens,
        entitlements=EntitlementClient(settings.licensing_url, tokens, client),
        registry=registry or HttpRegistry(client, settings.registry_url, tokens),
        secret=secret,
    )


def create_app(settings: Settings | None = None, *, wiring: Wiring | None = None) -> FastAPI:
    settings = settings or (wiring.settings if wiring else Settings.from_env())
    configure_logging(MODULE_ID, settings.log_level)
    owned = wiring is None
    w = wiring or wire(settings)
    identity = settings.identity_url.rstrip("/")
    auth = Auth(
        TokenVerifier(f"{identity}/internal/v1/jwks", w.http),
        ModuleManifest.load(settings.manifest_path),
        w.entitlements,
    )
    store = DraftStore(w.engine)
    catalog = Catalog(providers=settings.providers, tools=settings.tools)
    services = Services(
        drafts=DraftService(store, w.registry, catalog),
        codec=CursorCodec(w.secret),
    )

    async def identity_ready() -> None:
        response = await w.http.get(f"{identity}/internal/v1/jwks", timeout=2.0)
        response.raise_for_status()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if owned:
            await w.http.aclose()
            await w.engine.dispose()

    app = FastAPI(title="Agent OS Studio", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    # The registry is only needed to publish; editing stays available without it.
    app.include_router(health_router({"database": store.ping, "identity": identity_ready}))
    app.include_router(build_router(auth, services))
    return app
