import os
import shutil
import socket
import subprocess
import time
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest

from agentos_bootstrap.catalog import Module

NATS_IMAGE = os.environ.get("AGENTOS_TEST_NATS_IMAGE", "nats:2.11-alpine")

MODULES = [
    Module("identity", database=True, publishes=(), consumes=()),
    Module("registry", database=True, publishes=("agent.registered.v1",), consumes=()),
    Module("api-gateway", database=False, publishes=(), consumes=()),
]


@pytest.fixture
def nats_server_factory(tmp_path: Path) -> Iterator[Callable[[Path], str]]:
    if shutil.which("docker") is None:
        pytest.skip("docker is required for broker integration tests")
    started: list[str] = []

    def start(config_path: Path) -> str:
        config_path.chmod(0o644)
        container = subprocess.check_output(
            ["docker", "run", "-d", "--rm", "-p", "127.0.0.1::4222",
             "-v", f"{config_path}:/etc/nats/nats.json:ro",
             NATS_IMAGE, "-c", "/etc/nats/nats.json"],
            text=True,
        ).strip()  # fmt: skip
        started.append(container)
        mapping = subprocess.check_output(["docker", "port", container, "4222/tcp"], text=True)
        port = int(mapping.splitlines()[0].rsplit(":", 1)[1])
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            with socket.socket() as sock:
                if sock.connect_ex(("127.0.0.1", port)) == 0:
                    return f"nats://127.0.0.1:{port}"
            time.sleep(0.2)
        raise TimeoutError("nats did not start")

    yield start
    for container in started:
        subprocess.run(["docker", "rm", "-f", container], capture_output=True, check=False)
