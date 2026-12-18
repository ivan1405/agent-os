"""Real NATS JetStream and PostgreSQL for recovery tests. Nothing here is mocked."""

import os
import shutil
import subprocess
import time
import uuid
from collections.abc import Iterator
from pathlib import Path

import psycopg
import pytest
from psycopg import sql

from agentos_tests.compose import free_port
from agentos_tests.containers import POSTGRES_IMAGE, NatsServer, docker_cli


@pytest.fixture(scope="session")
def docker() -> None:
    if shutil.which("docker") is None:
        pytest.skip("needs Docker to run NATS and PostgreSQL")


@pytest.fixture
def nats_server(docker: None, tmp_path: Path) -> Iterator[NatsServer]:
    server = NatsServer(tmp_path / "nats.json")
    yield server
    server.remove()


@pytest.fixture(scope="session")
def postgres_admin_url(docker: None) -> Iterator[str]:
    """AGENTOS_TEST_DATABASE_URL (as in CI) or a throwaway PostgreSQL container."""
    configured = os.environ.get("AGENTOS_TEST_DATABASE_URL")
    if configured:
        yield configured.replace("postgresql+psycopg://", "postgresql://")
        return
    port = free_port()
    container = docker_cli(
        "run", "-d", "-e", "POSTGRES_PASSWORD=test", "-p", f"127.0.0.1:{port}:5432", POSTGRES_IMAGE
    )
    url = f"postgresql://postgres:test@127.0.0.1:{port}/postgres"
    try:
        deadline = time.monotonic() + 60
        while True:
            try:
                psycopg.connect(url, connect_timeout=2).close()
                break
            except psycopg.OperationalError:
                if time.monotonic() > deadline:
                    raise
                time.sleep(0.5)
        yield url
    finally:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)


@pytest.fixture
def database_url(postgres_admin_url: str) -> Iterator[str]:
    """A fresh database per test, as each module owns its own database."""
    name = f"resilience_{uuid.uuid4().hex[:10]}"
    with psycopg.connect(postgres_admin_url, autocommit=True) as admin:
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    base, _ = postgres_admin_url.rsplit("/", 1)
    yield f"{base}/{name}".replace("postgresql://", "postgresql+psycopg://")
    with psycopg.connect(postgres_admin_url, autocommit=True) as admin:
        admin.execute(
            sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(name))
        )
