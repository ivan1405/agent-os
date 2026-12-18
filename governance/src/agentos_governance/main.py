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

from agentos_governance.adapters.cursor import CursorCodec
from agentos_governance.adapters.requirements import (
    EntitlementGovernanceLicense,
    IdentityApprovalRequirements,
    StaticApprovalRequirements,
)
from agentos_governance.api.routes import internal_router, public_router
from agentos_governance.application.ports import ApprovalRequirements
from agentos_governance.application.service import MODULE_ID, GovernanceService
from agentos_governance.settings import Settings, parse_static_requirements


def manifest_path() -> Path:
    default = Path(__file__).resolve().parents[2] / "module.yaml"
    return Path(os.environ.get("AGENTOS_MODULE_MANIFEST", default))


@dataclass
class Container:
    engine: AsyncEngine
    auth: Auth
    service: GovernanceService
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
    requirements: ApprovalRequirements
    if settings.requirements_source == "static":
        requirements = StaticApprovalRequirements(
            parse_static_requirements(settings.static_requirements)
        )
    else:
        requirements = IdentityApprovalRequirements(settings.identity_url, tokens, http)
    cursor_key = hmac.new(secret.encode(), b"governance-cursor-v1", hashlib.sha256).digest()
    service = GovernanceService(
        engine, requirements, EntitlementGovernanceLicense(entitlements), CursorCodec(cursor_key)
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

    app = FastAPI(title="Agent OS Governance", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    app.include_router(health_router({"database": database_ready}))
    app.include_router(public_router(container.auth, container.service))
    app.include_router(internal_router(container.auth, container.service))
    return app
