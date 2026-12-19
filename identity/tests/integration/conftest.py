import asyncio
import os
import shutil
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL, make_url
from sqlalchemy.ext.asyncio import create_async_engine

from agentos_identity.adapters.migrations import upgrade
from agentos_identity.adapters.passwords import Passwords
from agentos_identity.adapters.seed import seed_dev_accounts
from agentos_identity.adapters.store import IdentityStore
from agentos_identity.config import Settings
from agentos_identity.main import create_app
from tests.conftest import DEV_ACCOUNTS, MANIFEST, MODULE_ROOT

POSTGRES_IMAGE = os.environ.get("AGENTOS_TEST_POSTGRES_IMAGE", "postgres:17-alpine")
ALEMBIC_INI = MODULE_ROOT / "alembic.ini"

pytestmark = pytest.mark.integration


def _docker_postgres() -> Iterator[URL]:
    container = subprocess.check_output(
        ["docker", "run", "-d", "--rm", "-p", "127.0.0.1::5432",
         "-e", "POSTGRES_PASSWORD=test", POSTGRES_IMAGE],
        text=True,
    ).strip()  # fmt: skip
    try:
        mapping = subprocess.check_output(["docker", "port", container, "5432/tcp"], text=True)
        port = int(mapping.splitlines()[0].rsplit(":", 1)[1])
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


def create_database(admin_url: URL) -> URL:
    name = f"identity_test_{uuid.uuid4().hex[:12]}"
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    engine.dispose()
    return admin_url.set(database=name)


def drop_database(admin_url: URL, url: URL) -> None:
    engine = create_engine(admin_url, isolation_level="AUTOCOMMIT")
    with engine.connect() as conn:
        conn.execute(text(f'DROP DATABASE IF EXISTS "{url.database}" WITH (FORCE)'))
    engine.dispose()


async def _seed(url: URL) -> None:
    engine = create_async_engine(url)
    try:
        await seed_dev_accounts(
            IdentityStore(engine), DEV_ACCOUNTS, Passwords(), env="development", samples=True
        )
    finally:
        await engine.dispose()


@pytest.fixture(scope="session")
def database_url(admin_url: URL) -> Iterator[URL]:
    url = create_database(admin_url)
    try:
        upgrade(url, ALEMBIC_INI)
        asyncio.run(_seed(url))
        yield url
    finally:
        drop_database(admin_url, url)


@pytest.fixture
def settings(database_url: URL, secrets_dir: Path) -> Settings:
    return Settings(
        env="development",
        secrets_dir=secrets_dir,
        database_url=database_url,
        manifest_path=MANIFEST,
        dev_accounts_path=DEV_ACCOUNTS,
    )


@pytest.fixture
async def app(settings: Settings) -> AsyncIterator[FastAPI]:
    application = create_app(settings)
    async with application.router.lifespan_context(application):
        yield application


@pytest.fixture
async def client(app: FastAPI) -> AsyncIterator[httpx.AsyncClient]:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://testserver"
    ) as http:
        yield http
