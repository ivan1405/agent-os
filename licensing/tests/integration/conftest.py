import asyncio
import os
import shutil
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import pytest
from agentos_messaging import Publisher
from agentos_messaging.testing import InMemoryBroker
from fastapi import FastAPI
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url

from agentos_licensing.adapters.migrations import upgrade
from agentos_licensing.config import Settings
from agentos_licensing.main import create_app
from tests.conftest import CATALOG, MANIFEST, MODULE_ROOT, Tokens

POSTGRES_IMAGE = os.environ.get("AGENTOS_TEST_POSTGRES_IMAGE", "postgres:17-alpine")
ALEMBIC_INI = MODULE_ROOT / "alembic.ini"

pytestmark = pytest.mark.integration


def wait_for_port(port: int, timeout: float = 30.0) -> None:
    import socket

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise TimeoutError(f"port {port} did not open")


def published_port(container: str, port: str) -> int:
    mapping = subprocess.check_output(["docker", "port", container, port], text=True)
    return int(mapping.splitlines()[0].rsplit(":", 1)[1])


def _docker_postgres() -> Iterator[URL]:
    container = subprocess.check_output(
        ["docker", "run", "-d", "--rm", "-p", "127.0.0.1::5432",
         "-e", "POSTGRES_PASSWORD=test", POSTGRES_IMAGE],
        text=True,
    ).strip()  # fmt: skip
    try:
        port = published_port(container, "5432/tcp")
        url = make_url(f"postgresql+psycopg://postgres:test@127.0.0.1:{port}/postgres")
        deadline = time.monotonic() + 60
        while True:
            try:
                engine = create_engine(url)
                with engine.connect() as conn:
                    conn.execute(text("SELECT 1"))
                engine.dispose()
                break
            except Exception:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.5)
        yield url
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)


@pytest.fixture(scope="session")
def admin_url() -> Iterator[URL]:
    configured = os.environ.get("AGENTOS_TEST_DATABASE_URL")
    if configured:
        yield make_url(configured)
        return
    if shutil.which("docker") is None:
        pytest.skip("set AGENTOS_TEST_DATABASE_URL or install docker for integration tests")
    yield from _docker_postgres()


def create_database(admin_url: URL, template: str | None = None) -> URL:
    name = f"licensing_test_{uuid.uuid4().hex[:12]}"
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        suffix = f' TEMPLATE "{template}"' if template else ""
        conn.execute(text(f'CREATE DATABASE "{name}"{suffix}'))
    engine.dispose()
    return admin_url.set(database=name)


def drop_database(admin_url: URL, url: URL) -> None:
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'))
    engine.dispose()


@pytest.fixture(scope="session")
def migrated_template(admin_url: URL) -> Iterator[str]:
    url = create_database(admin_url)
    try:
        upgrade(url, ALEMBIC_INI)
        assert url.database is not None
        yield url.database
    finally:
        drop_database(admin_url, url)


@pytest.fixture
def database_url(admin_url: URL, migrated_template: str) -> Iterator[URL]:
    url = create_database(admin_url, migrated_template)
    try:
        yield url
    finally:
        drop_database(admin_url, url)


class Clock:
    def __init__(self) -> None:
        self.now = datetime.now(UTC).replace(microsecond=0)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def broker() -> InMemoryBroker:
    return InMemoryBroker()


def settings_for(database_url: URL, secrets_dir: Path, nats_url: str = "nats://unused:4222"):  # type: ignore[no-untyped-def]
    return Settings(
        env="test",
        secrets_dir=secrets_dir,
        database_url=database_url,
        manifest_path=MANIFEST,
        catalog_path=CATALOG,
        identity_url="http://identity.test",
        nats_url=nats_url,
        expiry_interval_seconds=3600,
    )


@pytest.fixture
def settings(database_url: URL, secrets_dir: Path) -> Settings:
    return settings_for(database_url, secrets_dir)


def in_memory(broker: InMemoryBroker) -> Callable[[], Awaitable[Publisher]]:
    async def connect() -> Publisher:
        return broker

    return connect


@pytest.fixture
async def app(
    settings: Settings, tokens: Tokens, broker: InMemoryBroker, clock: Clock
) -> AsyncIterator[FastAPI]:
    application = create_app(settings, connect=in_memory(broker), http=tokens.http(), clock=clock)
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://licensing"
    ) as http:
        yield http


async def eventually(condition: Callable[[], bool], seconds: float = 10.0) -> None:
    deadline = time.monotonic() + seconds
    while not condition():
        if time.monotonic() > deadline:
            raise AssertionError("condition not met in time")
        await asyncio.sleep(0.05)
