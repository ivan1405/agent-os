import asyncio
import contextlib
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
from agentos_messaging import BrokerUser, EventEnvelope, JetStreamBroker, nats_config
from nats.js.api import StreamConfig
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.ext.asyncio import create_async_engine

from agentos_registry.cli import migrate
from agentos_registry.config import Settings
from agentos_registry.main import create_app

NATS_IMAGE = os.environ.get("AGENTOS_TEST_NATS_IMAGE", "nats:2.11-alpine")
REGISTRY_EVENTS = [
    "agent.registered.v1",
    "agent.updated.v1",
    "agent.version.published.v1",
    "agent.version.withdrawn.v1",
]
TABLES = "agents, agent_grants, agent_versions, idempotency_keys, agent_card_imports, event_outbox"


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
    """A fresh, migrated database per test session on the AGENTOS_TEST_DATABASE_URL server."""
    admin_url = os.environ.get("AGENTOS_TEST_DATABASE_URL")
    if not admin_url:
        pytest.skip("AGENTOS_TEST_DATABASE_URL is not set")
    name = f"registry_it_{uuid.uuid4().hex[:12]}"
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
        conn.execute(text(f"TRUNCATE {TABLES} CASCADE"))
    engine.dispose()
    return database_url


@pytest.fixture(scope="session")
def nats_url(tmp_path_factory: pytest.TempPathFactory) -> Iterator[str]:
    if shutil.which("docker") is None:
        pytest.skip("docker is required for broker integration tests")
    users = [
        BrokerUser("registry", "registry-test", publishes=REGISTRY_EVENTS),
        BrokerUser("probe", "probe-test", consumes=REGISTRY_EVENTS),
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


class EventProbe:
    """Reads registry events from JetStream as a separate broker user."""

    def __init__(self, broker: JetStreamBroker) -> None:
        self._broker = broker
        self.received: list[EventEnvelope] = []

    async def wait_for(
        self, predicate: Callable[[list[EventEnvelope]], bool], seconds: float = 10.0
    ) -> list[EventEnvelope]:
        stop = asyncio.Event()
        done = asyncio.Event()

        async def handle(envelope: EventEnvelope) -> None:
            if envelope not in self.received:
                self.received.append(envelope)
            if predicate(self.received):
                done.set()

        tasks = [
            asyncio.create_task(self._broker.consume(ref, handle, stop=stop))
            for ref in REGISTRY_EVENTS
        ]
        if not predicate(self.received):
            with contextlib.suppress(TimeoutError):
                async with asyncio.timeout(seconds):
                    await done.wait()
        stop.set()
        await asyncio.gather(*tasks)
        return self.received


@pytest.fixture
async def probe(nats_url: str) -> AsyncIterator[EventProbe]:
    admin = await nats.connect(nats_url, user="admin", password="admin-test")
    await admin.jetstream().purge_stream("EVENTS")
    for info in await admin.jetstream().consumers_info("EVENTS"):
        await admin.jetstream().delete_consumer("EVENTS", info.name)
    await admin.close()
    broker = await JetStreamBroker.connect(
        nats_url, service_id="probe", user="probe", password="probe-test"
    )
    yield EventProbe(broker)
    await broker.close()


Client = httpx.AsyncClient
Headers = Callable[..., dict[str, str]]


@pytest.fixture
async def registry(
    clean_database: str,
    nats_url: str,
    probe: EventProbe,
    jwks: dict[str, Any],
    tmp_path: Path,
) -> AsyncIterator[Client]:
    (tmp_path / "service_secret").write_text("integration-service-secret")

    def identity(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/internal/v1/jwks"
        return httpx.Response(200, json=jwks)

    http = httpx.AsyncClient(transport=httpx.MockTransport(identity))
    engine = create_async_engine(clean_database)
    broker = await JetStreamBroker.connect(
        nats_url, service_id="registry", user="registry", password="registry-test"
    )
    settings = Settings(secrets_dir=tmp_path, database_url_override=clean_database)
    app = create_app(settings, engine=engine, broker=broker, http=http)
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://registry") as client:
            yield client
    await broker.close()
    await engine.dispose()
    await http.aclose()


@pytest.fixture
def as_user(
    user_token: Callable[[uuid.UUID, uuid.UUID, str], str],
) -> Callable[[uuid.UUID, uuid.UUID, str], dict[str, str]]:
    def headers(user_id: uuid.UUID, tenant_id: uuid.UUID, role: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {user_token(user_id, tenant_id, role)}"}

    return headers


@pytest.fixture
def as_service(service_token: Callable[[str], str]) -> Callable[[str], dict[str, str]]:
    def headers(service_id: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {service_token(service_id)}"}

    return headers


Wait = Callable[[], Awaitable[None]]
