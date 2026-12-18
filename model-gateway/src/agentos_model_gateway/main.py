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
    read_secret,
)
from fastapi import FastAPI

from agentos_model_gateway.adapters.anthropic import AnthropicProvider
from agentos_model_gateway.adapters.local import LocalProvider
from agentos_model_gateway.adapters.openai import OpenAIProvider
from agentos_model_gateway.api.routes import build_router
from agentos_model_gateway.application.complete import Gateway
from agentos_model_gateway.application.ports import Provider
from agentos_model_gateway.config import MODULE_ID, Settings


def build_providers(settings: Settings, http: httpx.AsyncClient) -> dict[str, Provider]:
    """The local provider is always on. Live providers need an explicit opt-in and a key file."""
    providers: dict[str, Provider] = {"local": LocalProvider()}
    keys = settings.provider_keys_dir
    if "openai" in settings.live_providers:
        providers["openai"] = OpenAIProvider(
            http,
            read_secret(keys / "openai_api_key"),
            base_url=settings.openai_base_url,
            models=settings.openai_models,
        )
    if "anthropic" in settings.live_providers:
        providers["anthropic"] = AnthropicProvider(
            http,
            read_secret(keys / "anthropic_api_key"),
            base_url=settings.anthropic_base_url,
            models=settings.anthropic_models,
        )
    return providers


def create_app(
    settings: Settings | None = None, *, http: httpx.AsyncClient | None = None
) -> FastAPI:
    settings = settings or Settings.from_env()
    configure_logging(MODULE_ID, settings.log_level)
    client = http or httpx.AsyncClient()
    identity = settings.identity_url.rstrip("/")
    tokens = ServiceTokenProvider(
        identity, MODULE_ID, read_secret(settings.secrets_dir / "service_secret"), client
    )
    entitlements = EntitlementClient(settings.licensing_url, tokens, client)
    auth = Auth(
        TokenVerifier(f"{identity}/internal/v1/jwks", client),
        ModuleManifest.load(settings.manifest_path),
        entitlements,
    )
    gateway = Gateway(build_providers(settings, client))

    async def identity_ready() -> None:
        response = await client.get(f"{identity}/internal/v1/jwks", timeout=2.0)
        response.raise_for_status()

    @asynccontextmanager
    async def lifespan(_: FastAPI) -> AsyncIterator[None]:
        yield
        if http is None:
            await client.aclose()

    app = FastAPI(title="Agent OS Model Gateway", version="0.1.0", lifespan=lifespan)
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    app.include_router(health_router({"identity": identity_ready}))
    app.include_router(build_router(auth, gateway, entitlements))
    return app
