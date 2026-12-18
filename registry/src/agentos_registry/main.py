import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

import httpx
from agentos_auth import Auth, ModuleManifest, TokenVerifier
from agentos_messaging import JetStreamBroker, Publisher
from agentos_messaging.outbox import OutboxRelay
from agentos_service_kit import (
    CorrelationIdMiddleware,
    configure_logging,
    health_router,
    install_error_handlers,
)
from fastapi import FastAPI
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from agentos_registry.adapters.repository import SqlUnitOfWork
from agentos_registry.adapters.tables import event_outbox
from agentos_registry.api.internal import internal_router
from agentos_registry.api.public import public_router
from agentos_registry.application.cursors import Cursors
from agentos_registry.application.service import RegistryService
from agentos_registry.config import MODULE_ID, Settings

_log = logging.getLogger("agentos.registry")
BROKER_CONNECT_ATTEMPTS = 30


async def connect_broker(settings: Settings) -> JetStreamBroker:
    password = settings.broker_password()
    for attempt in range(1, BROKER_CONNECT_ATTEMPTS + 1):
        try:
            return await JetStreamBroker.connect(
                settings.nats_url, service_id=MODULE_ID, user=MODULE_ID, password=password
            )
        except Exception:
            if attempt == BROKER_CONNECT_ATTEMPTS:
                raise
            _log.warning("broker unavailable; retrying", extra={"fields": {"attempt": attempt}})
            await asyncio.sleep(min(attempt, 5))
    raise RuntimeError("unreachable")


def create_app(
    settings: Settings | None = None,
    *,
    engine: AsyncEngine | None = None,
    broker: Publisher | None = None,
    http: httpx.AsyncClient | None = None,
) -> FastAPI:
    settings = settings or Settings.from_env()
    configure_logging(MODULE_ID, settings.log_level)
    http_client = http or httpx.AsyncClient()
    database = engine or create_async_engine(settings.database_url(), pool_pre_ping=True)
    auth = Auth(
        TokenVerifier(settings.jwks_url, http_client), ModuleManifest.load(settings.manifest_path)
    )
    service = RegistryService(SqlUnitOfWork(database), Cursors(settings.cursor_key()))
    state: dict[str, Any] = {"broker": broker}

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        owned = None
        if state["broker"] is None:
            owned = await connect_broker(settings)
            state["broker"] = owned
        stop = asyncio.Event()
        relay = OutboxRelay(database, event_outbox, state["broker"])
        task = asyncio.create_task(relay.run(stop)) if settings.relay_enabled else None
        try:
            yield
        finally:
            stop.set()
            if task is not None:
                await task
            if owned is not None:
                await owned.close()
            if http is None:
                await http_client.aclose()
            if engine is None:
                await database.dispose()

    async def database_ready() -> None:
        async with database.connect() as conn:
            await conn.execute(text("SELECT 1"))

    async def broker_ready() -> None:
        current = state["broker"]
        if current is None:
            raise ConnectionError("broker not connected")
        check = getattr(current, "check", None)
        if check is not None:
            await check()

    app = FastAPI(
        title="Agent OS Registry",
        version="0.1.0",
        lifespan=lifespan,
        docs_url=None if settings.env == "production" else "/docs",
        redoc_url=None,
    )
    app.state.service = service
    app.add_middleware(CorrelationIdMiddleware)
    install_error_handlers(app)
    app.include_router(health_router({"database": database_ready, "broker": broker_ready}))
    app.include_router(public_router(auth))
    app.include_router(internal_router(auth))
    return app
