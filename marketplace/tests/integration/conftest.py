import asyncio
import contextlib
import json
import os
import shutil
import socket
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from pathlib import Path
from typing import Any

import httpx
import nats
import pytest
from agentos_auth import ServiceTokenProvider
from agentos_messaging import BrokerUser, EventEnvelope, JetStreamBroker, nats_config
from nats.js.api import StreamConfig
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from agentos_marketplace.adapters.registry_client import RegistryClient
from agentos_marketplace.application.events import (
    APPROVAL_DECIDED,
    CONSUMED_EVENTS,
    REGISTRY_EVENTS,
)
from agentos_marketplace.cli import migrate
from agentos_marketplace.config import Settings
from agentos_marketplace.main import create_app
from agentos_marketplace.worker import run_projection
from tests.conftest import CONTOSO, FABRIKAM, NORTHWIND
from tests.fakes import SERVICE_TOKEN, FakeRegistry

NATS_IMAGE = os.environ.get("AGENTOS_TEST_NATS_IMAGE", "nats:2.11-alpine")
TABLES = "agent_projections, listings, listing_members, listing_comments, event_inbox"
LICENSED = {str(NORTHWIND): "active", str(CONTOSO): "active", str(FABRIKAM): "none"}


def _wait_for_port(port: int, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise TimeoutError(f"port {port} did not open")


@pytest.fixture(scope="session")
def database_url() -> Iterator[str]:
    admin_url = os.environ.get("AGENTOS_TEST_DATABASE_URL")
    if not admin_url:
        pytest.skip("AGENTOS_TEST_DATABASE_URL is not set")
    name = f"marketplace_it_{uuid.uuid4().hex[:12]}"
    admin = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(admin_url).set(database=name).render_as_string(hide_password=False)
    migrate(Settings(database_url_override=url))
    yield url
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE "{name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture
def clean_database(database_url: str) -> str:
    engine = create_engine(database_url)
    with engine.begin() as conn:
        conn.execute(text(f"TRUNCATE {TABLES}"))
    engine.dispose()
    return database_url


@pytest.fixture(scope="session")
def nats_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    if shutil.which("docker") is None:
        pytest.skip("docker is required for broker integration tests")
    users = [
        BrokerUser("registry", "registry-test", publishes=list(REGISTRY_EVENTS)),
        BrokerUser("governance", "governance-test", publishes=[APPROVAL_DECIDED]),
        BrokerUser("marketplace", "marketplace-test", consumes=list(CONSUMED_EVENTS)),
    ]
    config = tmp_path_factory.mktemp("nats") / "nats.json"
    config.write_text(nats_config(users, "admin-test", store_dir="/tmp/js"))  # noqa: S108
    config.chmod(0o644)
    container = subprocess.check_output(
        [
            "docker", "run", "-d", "--rm", "-p", "127.0.0.1::4222",
            "-v", f"{config}:/etc/nats/nats.json:ro", NATS_IMAGE, "-c", "/etc/nats/nats.json",
        ],
        text=True,
    ).strip()  # fmt: skip
    try:
        mapping = subprocess.check_output(["docker", "port", container, "4222/tcp"], text=True)
        port = int(mapping.splitlines()[0].rsplit(":", 1)[1])
        _wait_for_port(port)
        url = f"nats://127.0.0.1:{port}"

        async def create_stream() -> None:
            admin = await nats.connect(url, user="admin", password="admin-test")
            await admin.jetstream().add_stream(
                StreamConfig(name="EVENTS", subjects=["events.>"], duplicate_window=120)
            )
            await admin.close()

        asyncio.run(create_stream())
        yield url
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)


@pytest.fixture
async def fresh_stream(nats_url: str) -> str:
    admin = await nats.connect(nats_url, user="admin", password="admin-test")
    await admin.jetstream().purge_stream("EVENTS")
    for info in await admin.jetstream().consumers_info("EVENTS"):
        await admin.jetstream().delete_consumer("EVENTS", info.name)
    await admin.close()
    return nats_url


@pytest.fixture
def fake_registry() -> FakeRegistry:
    return FakeRegistry()


class FakeGovernance:
    """Core approval setting (identity) and governance decisions, per the governance contract."""

    def __init__(self) -> None:
        self.required: dict[str, list[str]] = {}
        self.core_down = False
        self.down = False
        self.decision: dict[str, Any] = {"allowed": True, "reason": "approved"}
        self.queries: list[dict[str, Any]] = []

    def requirements(self, tenant: str) -> httpx.Response:
        if self.core_down:
            return httpx.Response(503, json={"error": {"code": "unavailable", "message": "x"}})
        actions = self.required.get(tenant, [])
        return httpx.Response(200, json={"tenant_id": tenant, "required_actions": actions})

    def decide(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {SERVICE_TOKEN}"
        if self.down:
            return httpx.Response(503, json={"error": {"code": "unavailable", "message": "x"}})
        query = json.loads(request.content)
        self.queries.append(query)
        return httpx.Response(
            200,
            json={
                "required": True,
                "approval_id": None,
                "policy_id": None,
                "policy_revision": None,
                "checked_at": "2026-12-18T19:30:00Z",
                **self.decision,
            },
        )


@pytest.fixture
def fake_governance() -> FakeGovernance:
    return FakeGovernance()


@pytest.fixture
def platform(
    fake_registry: FakeRegistry, fake_governance: FakeGovernance, jwks: dict[str, Any]
) -> httpx.MockTransport:
    """Identity, licensing, registry and governance as seen from marketplace over HTTP."""

    def route(request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        if host == "identity" and path == "/internal/v1/jwks":
            return httpx.Response(200, json=jwks)
        if host == "identity" and path.endswith("/approval-requirements"):
            assert request.headers["authorization"] == f"Bearer {SERVICE_TOKEN}"
            return fake_governance.requirements(path.split("/")[-2])
        if host == "governance" and path == "/internal/v1/decisions":
            return fake_governance.decide(request)
        if host == "identity" and path == "/internal/v1/service-tokens":
            body = request.read()
            assert b'"service_id":"marketplace"' in body.replace(b" ", b"")
            return httpx.Response(
                200, json={"access_token": SERVICE_TOKEN, "token_type": "Bearer", "expires_in": 900}
            )
        if host == "licensing" and path.startswith("/internal/v1/entitlements/"):
            assert request.headers["authorization"] == f"Bearer {SERVICE_TOKEN}"
            tenant, entitlement = path.rsplit("/", 2)[-2:]
            assert entitlement == "marketplace"
            return httpx.Response(200, json={"status": LICENSED.get(tenant, "none")})
        if host == "registry":
            return fake_registry.handle(request)
        return httpx.Response(404)

    return httpx.MockTransport(route)


@pytest.fixture
def settings(clean_database: str, tmp_path: Path) -> Settings:
    (tmp_path / "service_secret").write_text("integration-service-secret")
    return Settings(
        secrets_dir=tmp_path,
        database_url_override=clean_database,
        identity_url="http://identity",
        licensing_url="http://licensing",
        registry_url="http://registry",
        governance_url="http://governance",
    )


@pytest.fixture
async def engine(settings: Settings) -> AsyncIterator[AsyncEngine]:
    database = create_async_engine(settings.database_url())
    yield database
    await database.dispose()


@pytest.fixture
async def http(platform: httpx.MockTransport) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(transport=platform) as client:
        yield client


@pytest.fixture
async def marketplace(
    settings: Settings, engine: AsyncEngine, http: httpx.AsyncClient
) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(settings, engine=engine, http=http)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://marketplace") as client:
            yield client


@pytest.fixture
def registry_client(settings: Settings, http: httpx.AsyncClient) -> RegistryClient:
    tokens = ServiceTokenProvider(settings.identity_url, "marketplace", "secret", http)
    return RegistryClient(settings.registry_url, tokens, http)


@pytest.fixture
async def start_worker(
    fresh_stream: str, engine: AsyncEngine, registry_client: RegistryClient
) -> AsyncIterator[Callable[[], Awaitable[None]]]:
    """Start the projection worker (initial sync, then event consumers) against real NATS."""
    stop = asyncio.Event()
    tasks: list[asyncio.Task[None]] = []
    brokers: list[JetStreamBroker] = []

    async def start() -> None:
        broker = await JetStreamBroker.connect(
            fresh_stream, service_id="marketplace", user="marketplace", password="marketplace-test"
        )
        brokers.append(broker)
        tasks.append(
            asyncio.create_task(
                run_projection(registry_client, engine, broker, stop, resync_seconds=3600)
            )
        )

    yield start
    stop.set()
    with contextlib.suppress(Exception):
        await asyncio.wait_for(asyncio.gather(*tasks), timeout=10)
    for broker in brokers:
        await broker.close()


@pytest.fixture
async def publish_event(
    fresh_stream: str,
) -> AsyncIterator[Callable[[EventEnvelope], Awaitable[None]]]:
    broker = await JetStreamBroker.connect(
        fresh_stream, service_id="registry", user="registry", password="registry-test"
    )

    async def publish(envelope: EventEnvelope) -> None:
        assert await broker.publish(envelope) is True

    yield publish
    await broker.close()


@pytest.fixture
async def publish_approval(
    fresh_stream: str,
) -> AsyncIterator[Callable[[EventEnvelope], Awaitable[None]]]:
    broker = await JetStreamBroker.connect(
        fresh_stream, service_id="governance", user="governance", password="governance-test"
    )

    async def publish(envelope: EventEnvelope) -> None:
        assert await broker.publish(envelope) is True

    yield publish
    await broker.close()


@pytest.fixture
def as_user(
    user_token: Callable[[uuid.UUID, uuid.UUID, str], str],
) -> Callable[[uuid.UUID, uuid.UUID, str], dict[str, str]]:
    def headers(user_id: uuid.UUID, tenant_id: uuid.UUID, role: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {user_token(user_id, tenant_id, role)}"}

    return headers


async def eventually(
    probe: Callable[[], Awaitable[Any]], until: Callable[[Any], bool], seconds: float = 10.0
) -> Any:
    deadline = time.monotonic() + seconds
    value = await probe()
    while not until(value) and time.monotonic() < deadline:
        await asyncio.sleep(0.1)
        value = await probe()
    assert until(value), value
    return value
