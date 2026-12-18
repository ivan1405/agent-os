import json
import os
import shutil
import socket
import subprocess
import time
from collections.abc import AsyncIterator, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from agentos_messaging import EventEnvelope
from jsonschema import Draft202012Validator
from referencing import Registry, Resource
from sqlalchemy import create_engine, make_url, select, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from agentos_governance.adapters.tables import event_outbox
from agentos_governance.application.service import GovernanceService
from agentos_governance.cli import migrate
from agentos_governance.main import Container, create_app
from tests.conftest import GRACE, NORTHWIND, FakePlatform, FakeRequirements, build_test_container

NATS_IMAGE = os.environ.get("AGENTOS_TEST_NATS_IMAGE", "nats:2.11-alpine")
EVENTS = Path(__file__).resolve().parents[3] / "contracts/events"
AGENT = UUID("7a1b2c3d-0000-4000-8000-00000000000a")
SUITE = UUID("5a170000-0000-4000-8000-000000000001")
DIGEST_V1 = "sha256:" + "1" * 64
DIGEST_V2 = "sha256:" + "2" * 64
T0 = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def pytest_collection_modifyitems(items: list[pytest.Item]) -> None:
    for item in items:
        if "/integration/" in str(item.path):
            item.add_marker(pytest.mark.integration)


@pytest.fixture(scope="session")
def admin_url() -> str:
    url = os.environ.get("AGENTOS_TEST_DATABASE_URL")
    if not url:
        pytest.skip("AGENTOS_TEST_DATABASE_URL is not set")
    return url


@pytest.fixture
def database_url(admin_url: str) -> Iterator[str]:
    base = make_url(admin_url).set(drivername="postgresql+psycopg")
    name = f"governance_test_{uuid4().hex[:12]}"
    admin = create_engine(base, isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = base.set(database=name)
    try:
        migrate(url)
        yield url.render_as_string(hide_password=False)
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@pytest.fixture
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(database_url)
    yield engine
    await engine.dispose()


@pytest.fixture
async def container(
    engine: AsyncEngine, platform: FakePlatform, requirements: FakeRequirements
) -> AsyncIterator[Container]:
    container = build_test_container(engine, platform, requirements)
    yield container
    await container.aclose()


@pytest.fixture
def service(container: Container) -> GovernanceService:
    return container.service


@pytest.fixture
async def client(container: Container) -> AsyncIterator[httpx.AsyncClient]:
    transport = httpx.ASGITransport(app=create_app(container))
    async with httpx.AsyncClient(transport=transport, base_url="http://governance") as http:
        yield http


def version_event(
    version: int, digest: str, *, tenant: UUID = NORTHWIND, agent: UUID = AGENT
) -> EventEnvelope:
    return EventEnvelope.new(
        "agent.version.published.v1",
        producer="registry",
        tenant_id=tenant,
        data={
            "agent_id": str(agent),
            "version": version,
            "digest": digest,
            "kind": "native",
            "published_by": str(GRACE),
        },
    )


def evaluation_event(
    version: int, outcome: str, minute: int, *, tenant: UUID = NORTHWIND
) -> EventEnvelope:
    return EventEnvelope.new(
        "evaluation.completed.v1",
        producer="evaluations",
        tenant_id=tenant,
        occurred_at=T0 + timedelta(minutes=minute),
        data={
            "evaluation_id": str(uuid4()),
            "agent_id": str(AGENT),
            "agent_version": version,
            "suite_id": str(SUITE),
            "outcome": outcome,
            "passed": 3 if outcome == "passed" else 2,
            "failed": 0 if outcome == "passed" else 1,
        },
    )


async def outbox(engine: AsyncEngine) -> list[dict[str, Any]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            select(event_outbox.c.payload).order_by(event_outbox.c.created_at)
        )
        return [row.payload for row in rows]


def _registry() -> Registry:
    resources = [
        Resource.from_contents(json.loads(path.read_text()))
        for path in EVENTS.glob("*/v*/schema.json")
    ]
    return Registry().with_resources((r.id(), r) for r in resources)  # type: ignore[misc]


def validate_event(payload: dict[str, Any]) -> None:
    schema = json.loads(
        (EVENTS / payload["type"] / f"v{payload['version']}/schema.json").read_text()
    )
    Draft202012Validator(schema, registry=_registry()).validate(payload)


def _wait_for_port(port: int, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise TimeoutError(f"port {port} did not open")


@pytest.fixture
def nats_server(tmp_path: Path) -> Iterator[Callable[[str], str]]:
    """A throwaway nats-server 2.11 with the given config on a random host port."""
    if shutil.which("docker") is None:
        pytest.skip("docker is required for broker integration tests")
    started: list[str] = []

    def start(config: str) -> str:
        path = tmp_path / "nats.json"
        path.write_text(config)
        path.chmod(0o644)
        container = subprocess.check_output(
            [
                "docker", "run", "-d", "--rm", "-p", "127.0.0.1::4222",
                "-v", f"{path}:/etc/nats/nats.json:ro", NATS_IMAGE, "-c", "/etc/nats/nats.json",
            ],
            text=True,
        ).strip()  # fmt: skip
        started.append(container)
        mapping = subprocess.check_output(["docker", "port", container, "4222/tcp"], text=True)
        port = int(mapping.splitlines()[0].rsplit(":", 1)[1])
        _wait_for_port(port)
        return f"nats://127.0.0.1:{port}"

    yield start
    for container in started:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)
