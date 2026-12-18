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

from agentos_runtime.adapters.clients import (
    HttpApprovalRequirements,
    HttpGovernance,
    HttpLicensing,
    HttpModelGateway,
    HttpRegistry,
    StaticApprovalRequirements,
)
from agentos_runtime.adapters.local import BuiltinLocalProvider, RoutingGateway
from agentos_runtime.adapters.store import RunStore
from agentos_runtime.api.routes import Services, build_router
from agentos_runtime.application.cursors import CursorCodec
from agentos_runtime.application.ports import (
    ApprovalRequirements,
    Governance,
    Licensing,
    ModelGateway,
    Registry,
)
from agentos_runtime.application.runs import RunService
from agentos_runtime.application.usage_export import UsageExporter
from agentos_runtime.config import MODULE_ID, Settings
from agentos_runtime.domain.pricing import RateCard


@dataclass(frozen=True, slots=True)
class Wiring:
    """Everything a process needs; tests replace sibling-service adapters with fakes."""

    settings: Settings
    http: httpx.AsyncClient
    engine: AsyncEngine
    tokens: ServiceTokenProvider
    entitlements: EntitlementClient
    registry: Registry
    requirements: ApprovalRequirements
    governance: Governance
    licensing: Licensing
    gateway: ModelGateway
    rates: RateCard
    secret: str


def wire(
    settings: Settings,
    *,
    http: httpx.AsyncClient | None = None,
    engine: AsyncEngine | None = None,
    registry: Registry | None = None,
    requirements: ApprovalRequirements | None = None,
    governance: Governance | None = None,
    gateway: ModelGateway | None = None,
) -> Wiring:
    client = http or httpx.AsyncClient()
    secret = read_secret(settings.secrets_dir / "service_secret")
    tokens = ServiceTokenProvider(settings.identity_url.rstrip("/"), MODULE_ID, secret, client)
    entitlements = EntitlementClient(settings.licensing_url, tokens, client)
    if gateway is None:
        remote = HttpModelGateway(client, settings.model_gateway_url, tokens)
        gateway = (
            remote
            if settings.local_inference == "model-gateway"
            else RoutingGateway(BuiltinLocalProvider(), remote)
        )
    if requirements is None:
        requirements = (
            StaticApprovalRequirements.parse(settings.static_requirements)
            if settings.requirements_source == "static"
            else HttpApprovalRequirements(client, settings.identity_url, tokens)
        )
    return Wiring(
        settings=settings,
        http=client,
        engine=engine or create_async_engine(settings.database(), pool_pre_ping=True),
        tokens=tokens,
        entitlements=entitlements,
        registry=registry or HttpRegistry(client, settings.registry_url, tokens),
        requirements=requirements,
        governance=governance or HttpGovernance(client, settings.governance_url, tokens),
        licensing=HttpLicensing(entitlements),
        gateway=gateway,
        rates=RateCard.load(settings.rate_card_path),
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
    store = RunStore(w.engine)
    codec = CursorCodec(w.secret)
    services = Services(
        store=store,
        runs=RunService(store, w.registry, w.requirements, w.governance, w.rates),
        exporter=UsageExporter(store, codec),
        codec=codec,
        entitlements=w.entitlements,
        sse_poll_seconds=settings.sse_poll_seconds,
        sse_keepalive_seconds=settings.sse_keepalive_seconds,
        execution_grace_seconds=settings.execution_grace_seconds,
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

    app = FastAPI(title="Agent OS Runtime", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    app.include_router(health_router({"database": store.ping, "identity": identity_ready}))
    app.include_router(build_router(auth, services))
    return app
