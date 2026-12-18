"""Throwaway NATS and PostgreSQL containers on loopback ports for recovery tests."""

import os
import socket
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

from agentos_tests.compose import free_port

NATS_IMAGE = os.environ.get("AGENTOS_TEST_NATS_IMAGE", "nats:2.11-alpine")
POSTGRES_IMAGE = os.environ.get("AGENTOS_TEST_POSTGRES_IMAGE", "postgres:17-alpine")


def docker_cli(*args: str) -> str:
    return subprocess.run(
        ["docker", *args], capture_output=True, text=True, check=True
    ).stdout.strip()


def wait_for_port(port: int, timeout: float = 30.0) -> None:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        with socket.socket() as sock:
            if sock.connect_ex(("127.0.0.1", port)) == 0:
                return
        time.sleep(0.2)
    raise TimeoutError(f"port {port} did not open")


@dataclass
class NatsServer:
    """A nats-server container on a fixed loopback port so clients reconnect after restarts."""

    config: Path
    port: int = field(default_factory=free_port)
    container: str = ""

    @property
    def url(self) -> str:
        return f"nats://127.0.0.1:{self.port}"

    def start(self) -> None:
        if not self.container:
            self.config.chmod(0o644)
            self.container = docker_cli(
                "run", "-d", "-p", f"127.0.0.1:{self.port}:4222",
                "-v", f"{self.config}:/etc/nats/nats.json:ro",
                NATS_IMAGE, "-c", "/etc/nats/nats.json",
            )  # fmt: skip
        else:
            docker_cli("start", self.container)
        wait_for_port(self.port)

    def stop(self) -> None:
        """Broker outage: the container stops, its JetStream store survives for the restart."""
        docker_cli("stop", "--time", "2", self.container)

    def remove(self) -> None:
        if self.container:
            subprocess.run(["docker", "rm", "-f", self.container], capture_output=True, check=False)
