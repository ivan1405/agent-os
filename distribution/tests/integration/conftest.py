import asyncio
import os
import shutil
import subprocess
from collections.abc import Iterator
from pathlib import Path

import nats
import psycopg
import pytest
from agentos_messaging import STREAM
from psycopg import sql
from sqlalchemy.engine import make_url

from agentos_distribution.adapters.migrations import upgrade
from agentos_distribution.main import create_app
from agentos_distribution.settings import Settings
from tests.integration.fakes import SERVICE_SECRET, ServerThread, Siblings, free_port
from tests.integration.helpers import Approvals, Running, libpq
from tests.tokens import TokenMinter

MODULE_ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ["docker", "compose", "-p", "agentos-distribution-test", "-f"]
COMPOSE_FILE = str(MODULE_ROOT / "tests" / "compose.test.yaml")
COMPOSE_DATABASE_URL = (
    "postgresql+psycopg://distribution:distribution-test@127.0.0.1:55437/distribution"
)
COMPOSE_NATS_URL = "nats://127.0.0.1:54227"


@pytest.fixture(scope="session")
def backing_services() -> Iterator[tuple[str, str]]:
    """PostgreSQL 17 and NATS 2.11: from the environment (CI) or a throwaway Compose project."""
    database_url = os.environ.get("AGENTOS_TEST_DATABASE_URL")
    nats_url = os.environ.get("AGENTOS_TEST_NATS_URL")
    needed = [name for name, url in (("postgres", database_url), ("nats", nats_url)) if not url]
    if needed:
        if shutil.which("docker") is None:
            pytest.skip("Docker is required for the PostgreSQL and NATS integration tests")
        subprocess.run(
            [*COMPOSE, COMPOSE_FILE, "up", "-d", "--wait", *needed], check=True, capture_output=True
        )
    yield database_url or COMPOSE_DATABASE_URL, nats_url or COMPOSE_NATS_URL
    if needed and not os.environ.get("AGENTOS_TEST_KEEP_SERVICES"):
        subprocess.run([*COMPOSE, COMPOSE_FILE, "down", "-v"], check=False, capture_output=True)


def create_database(admin_url: str, name: str) -> str:
    with psycopg.connect(libpq(admin_url), autocommit=True) as conn:
        conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    return make_url(admin_url).set(database=name).render_as_string(hide_password=False)


def drop_database(admin_url: str, name: str) -> None:
    with psycopg.connect(libpq(admin_url), autocommit=True) as conn:
        conn.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
        )


@pytest.fixture(scope="session")
def database_url(backing_services: tuple[str, str]) -> Iterator[str]:
    admin_url = backing_services[0]
    name = f"distribution_test_{os.getpid()}"
    drop_database(admin_url, name)
    url = create_database(admin_url, name)
    upgrade(Settings(database_url=url, migrations_path=MODULE_ROOT / "migrations"))
    yield url
    drop_database(admin_url, name)


async def _ensure_stream(url: str) -> None:
    for _ in range(60):
        try:
            connection = await nats.connect(url, connect_timeout=1, allow_reconnect=False)
            break
        except Exception:
            await asyncio.sleep(0.5)
    else:
        raise RuntimeError("NATS did not start")
    await connection.jetstream().add_stream(name=STREAM, subjects=["events.>"])
    await connection.close()


@pytest.fixture(scope="session")
def nats_url(backing_services: tuple[str, str]) -> str:
    asyncio.run(_ensure_stream(backing_services[1]))
    return backing_services[1]


@pytest.fixture(scope="session")
def tokens() -> TokenMinter:
    return TokenMinter()


@pytest.fixture(scope="session")
def siblings(tokens: TokenMinter) -> Iterator[Siblings]:
    fake = Siblings(tokens)
    port = free_port()
    with ServerThread(fake.app(), port):
        fake.url = f"http://127.0.0.1:{port}"
        yield fake


@pytest.fixture(scope="session")
def distribution(
    database_url: str,
    nats_url: str,
    siblings: Siblings,
    tmp_path_factory: pytest.TempPathFactory,
) -> Iterator[Running]:
    secrets_dir = tmp_path_factory.mktemp("secrets")
    (secrets_dir / "service_secret").write_text(SERVICE_SECRET)
    (secrets_dir / "broker_password").write_text("synthetic-broker-password")
    port = free_port()
    settings = Settings(
        env="test",
        secrets_dir=secrets_dir,
        database_url=database_url,
        nats_url=nats_url,
        identity_url=siblings.url,
        licensing_url=siblings.url,
        registry_url=siblings.url,
        governance_url=siblings.url,
        runtime_url=siblings.url,
        manifest_path=MODULE_ROOT / "module.yaml",
        migrations_path=MODULE_ROOT / "migrations",
        local_mcp_url=f"http://127.0.0.1:{port}/mcp/v1",
        max_output_bytes=2048,
        run_wait_seconds=2.0,
        log_level="WARNING",
    )
    with ServerThread(create_app(settings), port):
        yield Running(f"http://127.0.0.1:{port}", settings)


@pytest.fixture
def approvals(
    siblings: Siblings, nats_url: str, database_url: str, distribution: Running
) -> Approvals:
    return Approvals(siblings, nats_url, database_url)
