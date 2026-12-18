import os
import shutil
import socket
import subprocess
import time
from collections.abc import Iterator
from pathlib import Path

import pytest

NATS_IMAGE = os.environ.get("AGENTOS_TEST_NATS_IMAGE", "nats:2.11-alpine")


def _wait_for_port(port: int, timeout: float = 15.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise TimeoutError(f"port {port} did not open")


@pytest.fixture
def nats_server_factory(tmp_path: Path) -> Iterator[object]:
    """Start a throwaway nats-server with a given config; skipped when Docker is unavailable."""
    if shutil.which("docker") is None:
        pytest.skip("docker is required for broker integration tests")
    started: list[str] = []

    def start(config: str) -> str:
        config_path = tmp_path / "nats.json"
        config_path.write_text(config)
        config_path.chmod(0o644)
        container = subprocess.check_output(
            [
                "docker", "run", "-d", "--rm", "-p", "127.0.0.1::4222",
                "-v", f"{config_path}:/etc/nats/nats.json:ro",
                NATS_IMAGE, "-c", "/etc/nats/nats.json",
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


@pytest.fixture
def database_url() -> str:
    url = os.environ.get("AGENTOS_TEST_DATABASE_URL")
    if not url:
        pytest.skip("AGENTOS_TEST_DATABASE_URL is not set")
    return url
