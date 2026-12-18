from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

import httpx
from agentos_auth import Auth, ModuleManifest, TokenVerifier
from agentos_service_kit import (
    CorrelationIdMiddleware,
    ReadinessCheck,
    health_router,
    install_error_handlers,
)
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import create_async_engine

from agentos_identity.adapters.cursors import Cursors
from agentos_identity.adapters.keys import SigningKeys
from agentos_identity.adapters.passwords import Passwords
from agentos_identity.adapters.ratelimit import LoginLimiter
from agentos_identity.adapters.service_clients import ServiceClients
from agentos_identity.adapters.store import IdentityStore
from agentos_identity.api.routes import Services, build_router
from agentos_identity.application.admin import Administration
from agentos_identity.application.auth import AuthService
from agentos_identity.application.service_tokens import ServiceTokenService
from agentos_identity.config import Settings

LOCAL_JWKS_URL = "http://identity.local/internal/v1/jwks"


def build_app(
    auth: Auth,
    checks: Mapping[str, ReadinessCheck],
    lifespan: Any = None,
) -> FastAPI:
    app = FastAPI(
        title="Agent OS Identity",
        version="1.0.0",
        summary="Users, tenants, memberships, sessions, service tokens and signing keys.",
        docs_url=None,
        redoc_url=None,
        openapi_url="/openapi.json",
        lifespan=lifespan,
    )
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    app.include_router(health_router(checks))
    app.include_router(build_router(auth))
    return app


def local_verifier(keys: SigningKeys) -> tuple[TokenVerifier, httpx.AsyncClient]:
    """Identity verifies its own tokens against its in-memory JWKS, without a network hop."""
    client = httpx.AsyncClient(
        transport=httpx.MockTransport(lambda _: httpx.Response(200, json=keys.jwks()))
    )
    return TokenVerifier(LOCAL_JWKS_URL, client), client


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or Settings.from_env()
    keys = SigningKeys.load(settings.secrets_dir)
    engine = create_async_engine(
        settings.database_url, pool_pre_ping=True, pool_size=5, max_overflow=5
    )
    store = IdentityStore(engine)
    services = Services(
        auth=AuthService(
            store,
            keys,
            Passwords(),
            LoginLimiter(settings.login_attempts, settings.login_window_seconds),
            access_ttl_seconds=settings.access_ttl_seconds,
            session_ttl_seconds=settings.session_ttl_seconds,
        ),
        service_tokens=ServiceTokenService(
            ServiceClients(settings.secrets_dir / "service_clients.json"),
            keys,
            ttl_seconds=settings.service_token_ttl_seconds,
        ),
        admin=Administration(store, Cursors(keys.derive("cursors"))),
        keys=keys,
        secure_cookies=settings.secure_cookies,
    )
    verifier, verifier_http = local_verifier(keys)

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        try:
            yield
        finally:
            await verifier_http.aclose()
            await engine.dispose()

    app = build_app(
        Auth(verifier, ModuleManifest.load(settings.manifest_path)),
        {"database": store.ping},
        lifespan,
    )
    app.state.services = services
    app.state.store = store
    return app


def contract_app(manifest_path: Path) -> FastAPI:
    """The app without runtime dependencies, used only to render the OpenAPI contract."""
    unused = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(503)))
    auth = Auth(TokenVerifier(LOCAL_JWKS_URL, unused), ModuleManifest.load(manifest_path))
    return build_app(auth, {})
