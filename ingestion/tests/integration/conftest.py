"""Real PostgreSQL 17 and NATS 2.11 for integration tests.

PostgreSQL: AGENTOS_TEST_DATABASE_URL (any database on a server where the role may create
databases), otherwise a throwaway Docker container on a random loopback port. Every test gets
its own database cloned from a migrated template.
"""

import json
import os
import shutil
import socket
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Callable, Iterator
from pathlib import Path
from typing import Any

import nats
import pytest
from agentos_messaging import BrokerUser, nats_config
from nats.js.api import StreamConfig
from referencing import Registry, Resource
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from agentos_ingestion.cli import migrate
from agentos_ingestion.config import load_settings

PG_IMAGE = os.environ.get("AGENTOS_TEST_POSTGRES_IMAGE", "postgres:17-alpine")
NATS_IMAGE = os.environ.get("AGENTOS_TEST_NATS_IMAGE", "nats:2.11-alpine")
CONTRACTS = Path(__file__).resolve().parents[3] / "contracts"
BROKER_PASSWORD = "ingestion-broker-test"
ADMIN_PASSWORD = "admin-broker-test"


def _port(container: str, inner: str) -> int:
    mapping = subprocess.check_output(["docker", "port", container, inner], text=True)
    return int(mapping.splitlines()[0].rsplit(":", 1)[1])


def _wait_for_port(port: int, timeout: float = 20.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise TimeoutError(f"port {port} did not open")


def _psycopg(url: str) -> str:
    parsed = make_url(url)
    return parsed.set(drivername="postgresql+psycopg").render_as_string(hide_password=False)


@pytest.fixture(scope="session")
def admin_url() -> Iterator[str]:
    configured = os.environ.get("AGENTOS_TEST_DATABASE_URL")
    if configured:
        yield _psycopg(configured)
        return
    if shutil.which("docker") is None:
        pytest.skip("set AGENTOS_TEST_DATABASE_URL or install Docker for integration tests")
    container = subprocess.check_output(
        [
            "docker", "run", "-d", "--rm", "--name", f"agentos-ingestion-test-{uuid.uuid4().hex[:8]}",
            "-p", "127.0.0.1::5432", "-e", "POSTGRES_PASSWORD=test", PG_IMAGE,
        ],
        text=True,
    ).strip()  # fmt: skip
    try:
        port = _port(container, "5432/tcp")
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            ready = subprocess.run(
                ["docker", "exec", container, "pg_isready", "-U", "postgres", "-h", "127.0.0.1"],
                capture_output=True,
                check=False,
            )
            if ready.returncode == 0:
                break
            time.sleep(0.3)
        _wait_for_port(port)
        yield f"postgresql+psycopg://postgres:test@127.0.0.1:{port}/postgres"
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)


def _admin(url: str) -> Any:
    return create_engine(url, isolation_level="AUTOCOMMIT", poolclass=NullPool)


@pytest.fixture(scope="session")
def template_db(admin_url: str) -> Iterator[str]:
    name = f"ingestion_tpl_{uuid.uuid4().hex[:10]}"
    admin = _admin(admin_url)
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = make_url(admin_url).set(database=name).render_as_string(hide_password=False)
    migrate(load_settings({}), url)
    yield name
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture
def database_url(admin_url: str, template_db: str) -> Iterator[str]:
    name = f"ingestion_t_{uuid.uuid4().hex[:10]}"
    admin = _admin(admin_url)
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}" TEMPLATE "{template_db}"'))
    yield make_url(admin_url).set(database=name).render_as_string(hide_password=False)
    with admin.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
    admin.dispose()


@pytest.fixture
async def engine(database_url: str) -> AsyncIterator[AsyncEngine]:
    engine = create_async_engine(database_url, poolclass=NullPool)
    yield engine
    await engine.dispose()


@pytest.fixture
def nats_url(tmp_path: Path) -> Iterator[str]:
    if shutil.which("docker") is None:
        pytest.skip("docker is required for broker integration tests")
    config = nats_config(
        [
            BrokerUser(
                "ingestion",
                BROKER_PASSWORD,
                publishes=["session.imported.v1", "usage.recorded.v1"],
            )
        ],
        ADMIN_PASSWORD,
    )
    config_path = tmp_path / "nats.json"
    config_path.write_text(config)
    config_path.chmod(0o644)
    container = subprocess.check_output(
        [
            "docker", "run", "-d", "--rm", "-p", "127.0.0.1::4222",
            "-v", f"{config_path}:/etc/nats/nats.json:ro", NATS_IMAGE, "-c", "/etc/nats/nats.json",
        ],
        text=True,
    ).strip()  # fmt: skip
    try:
        port = _port(container, "4222/tcp")
        _wait_for_port(port)
        yield f"nats://127.0.0.1:{port}"
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)


async def create_stream(url: str) -> None:
    admin = await nats.connect(url, user="admin", password=ADMIN_PASSWORD)
    await admin.jetstream().add_stream(
        StreamConfig(name="EVENTS", subjects=["events.>"], duplicate_window=120)
    )
    await admin.close()


async def stream_subjects(url: str) -> dict[str, int]:
    admin = await nats.connect(url, user="admin", password=ADMIN_PASSWORD)
    info = await admin.jetstream().stream_info("EVENTS", subjects_filter="events.>")
    await admin.close()
    return dict(info.state.subjects or {})


@pytest.fixture(scope="session")
def event_validator() -> Callable[[dict[str, Any]], None]:
    from jsonschema import Draft202012Validator

    resources = []
    for path in (CONTRACTS / "events").rglob("schema.json"):
        schema = json.loads(path.read_text())
        resources.append((schema["$id"], Resource.from_contents(schema)))
    registry: Registry[Any] = Registry().with_resources(resources)

    def validate(payload: dict[str, Any]) -> None:
        path = CONTRACTS / "events" / payload["type"] / f"v{payload['version']}" / "schema.json"
        schema = json.loads(path.read_text())
        Draft202012Validator(schema, registry=registry).validate(payload)

    return validate
