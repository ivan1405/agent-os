import hashlib
import hmac
import os
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from pathlib import Path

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

from agentos_evaluations.adapters.cursor import CursorCodec
from agentos_evaluations.adapters.runtime import EntitlementExecutionLicense, RuntimeLiveRunner
from agentos_evaluations.api.routes import public_router
from agentos_evaluations.application.service import MODULE_ID, EvaluationsService
from agentos_evaluations.settings import Settings


def manifest_path() -> Path:
    default = Path(__file__).resolve().parents[2] / "module.yaml"
    return Path(os.environ.get("AGENTOS_MODULE_MANIFEST", default))


@dataclass
class Container:
    engine: AsyncEngine
    auth: Auth
    service: EvaluationsService
    closers: list[Callable[[], Awaitable[None]]] = field(default_factory=list)

    async def aclose(self) -> None:
        for close in self.closers:
            await close()


def build_container(settings: Settings) -> Container:
    engine = create_async_engine(settings.database_url(), pool_pre_ping=True)
    http = httpx.AsyncClient()
    secret = settings.secret("service_secret")
    tokens = ServiceTokenProvider(settings.identity_url, MODULE_ID, secret, http)
    verifier = TokenVerifier(f"{settings.identity_url.rstrip('/')}/internal/v1/jwks", http)
    entitlements = EntitlementClient(settings.licensing_url, tokens, http)
    runner = RuntimeLiveRunner(settings.runtime_url, tokens, http) if settings.runtime_url else None
    cursor_key = hmac.new(secret.encode(), b"evaluations-cursor-v1", hashlib.sha256).digest()
    service = EvaluationsService(
        engine, CursorCodec(cursor_key), EntitlementExecutionLicense(entitlements), runner
    )
    auth = Auth(verifier, ModuleManifest.load(manifest_path()), entitlements)
    return Container(engine, auth, service, [http.aclose, engine.dispose])


def create_app(container: Container | None = None) -> FastAPI:
    if container is None:
        settings = Settings.from_env()
        configure_logging(MODULE_ID, settings.log_level)
        container = build_container(settings)
    engine = container.engine

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        await container.aclose()

    async def database_ready() -> None:
        async with engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    app = FastAPI(title="Agent OS Evaluations", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    app.include_router(health_router({"database": database_ready}))
    app.include_router(public_router(container.auth, container.service))
    return app
