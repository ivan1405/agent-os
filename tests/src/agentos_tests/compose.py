"""Docker Compose projects for tests: unique project names, loopback host ports, clean teardown."""

import json
import os
import socket
import subprocess
import time
import uuid
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from agentos_tests.repo import REPO_ROOT
from agentos_tests.topology import one_shot

# Lead-owned overlay requested in the PR (unique project name, loopback host ports). Used when
# present; AGENTOS_TEST_COMPOSE_FILES (os.pathsep-separated, repository-relative) overrides both.
TEST_OVERLAY = "compose.test.yaml"
ALL_PROFILES = ("*",)


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port: int = sock.getsockname()[1]
        return port


def compose_files(root: Path = REPO_ROOT) -> list[Path]:
    override = os.environ.get("AGENTOS_TEST_COMPOSE_FILES")
    if override:
        return [root / item for item in override.split(os.pathsep) if item]
    files = [root / "compose.yaml"]
    if (root / TEST_OVERLAY).is_file():
        files.append(root / TEST_OVERLAY)
    return files


def unique_project_name(suite: str) -> str:
    return f"agentos-test-{suite}-{uuid.uuid4().hex[:8]}"


@dataclass(frozen=True)
class Container:
    id: str
    name: str
    service: str
    state: str
    health: str
    exit_code: int


class ComposeError(RuntimeError):
    pass


class ComposeProject:
    """One isolated Compose project. Never touches the developer's `agentos` project."""

    def __init__(
        self,
        name: str,
        *,
        root: Path = REPO_ROOT,
        env: dict[str, str] | None = None,
        files: Sequence[Path] | None = None,
    ) -> None:
        self.name = name
        self.root = root
        self.files = list(files) if files is not None else compose_files(root)
        self.env = {**os.environ, **(env or {})}
        self.env.pop("COMPOSE_PROFILES", None)

    @classmethod
    def isolated(
        cls, suite: str, root: Path = REPO_ROOT, files: Sequence[Path] | None = None
    ) -> "ComposeProject":
        http_port = os.environ.get("AGENTOS_TEST_HTTP_PORT") or str(free_port())
        return cls(
            unique_project_name(suite),
            root=root,
            files=files,
            env={
                "AGENTOS_HTTP_PORT": http_port,
                "AGENTOS_ENV": "development",
                # The suites sign in as the synthetic accounts and run the simulated provider.
                "AGENTOS_SAMPLE_DATA": "on",
                "AGENTOS_DEV_LICENSES": "none",
                "AGENTOS_FINOPS_LIST_PRICES": "off",
            },
        )

    @property
    def http_port(self) -> int:
        return int(self.env.get("AGENTOS_HTTP_PORT", "8080"))

    @property
    def gateway_url(self) -> str:
        return os.environ.get("AGENTOS_TEST_GATEWAY_URL") or f"http://127.0.0.1:{self.http_port}"

    def command(self, *args: str, profiles: Iterable[str] = ()) -> list[str]:
        base = ["docker", "compose", "-p", self.name]
        for file in self.files:
            base += ["-f", str(file)]
        for profile in profiles:
            base += ["--profile", profile]
        return [*base, *args]

    def run(
        self,
        *args: str,
        profiles: Iterable[str] = (),
        check: bool = True,
        timeout: float = 900,
        input_text: str | None = None,
    ) -> subprocess.CompletedProcess[str]:
        command = self.command(*args, profiles=profiles)
        result = subprocess.run(
            command,
            cwd=self.root,
            env=self.env,
            capture_output=True,
            text=True,
            timeout=timeout,
            input=input_text,
            check=False,
        )
        if check and result.returncode != 0:
            raise ComposeError(
                f"{' '.join(command[3:])} failed ({result.returncode}):\n{result.stderr[-4000:]}"
            )
        return result

    def config(self, profiles: Iterable[str] = ()) -> dict[str, Any]:
        model: dict[str, Any] = json.loads(
            self.run("config", "--format", "json", profiles=profiles).stdout
        )
        return model

    def services(self, profiles: Iterable[str] = ()) -> set[str]:
        output = self.run("config", "--services", profiles=profiles).stdout
        return {line.strip() for line in output.splitlines() if line.strip()}

    def build(self, profiles: Iterable[str] = ()) -> None:
        """Build images ahead of a release, so `up(build=False)` only creates containers."""
        self.run("build", profiles=profiles, timeout=1800)

    def up(
        self,
        profiles: Iterable[str] = (),
        services: Iterable[str] = (),
        *,
        build: bool = True,
        no_deps: bool = False,
        force_recreate: bool = False,
        timeout_seconds: int = 600,
    ) -> None:
        """`up -d`, then wait for readiness. `--wait` is not used: it fails on one-shot jobs
        (secrets-init, *-provision, *-migrate) that exit 0 and that nothing depends on."""
        args = ["up", "-d"]
        if build:
            args.append("--build")
        if no_deps:
            args.append("--no-deps")
        if force_recreate:
            args.append("--force-recreate")
        try:
            self.run(*args, *services, profiles=profiles, timeout=timeout_seconds + 600)
        except ComposeError as exc:
            raise ComposeError(f"{exc}\n{self.diagnostics()}") from exc
        self.wait_ready(timeout_seconds)

    def wait_ready(self, timeout_seconds: float = 600) -> None:
        """Every job exited 0; every long-running container is running and healthy."""
        deadline = time.monotonic() + timeout_seconds
        while True:
            containers = self.containers()
            failed = [
                f"{c.service} exited ({c.exit_code})"
                for c in containers
                if c.state in ("exited", "dead") and (c.exit_code != 0 or not one_shot(c.service))
            ]
            if failed:
                raise ComposeError(f"{', '.join(failed)}\n{self.diagnostics()}")
            pending = [
                c.service
                for c in containers
                if (one_shot(c.service) and c.state != "exited")
                or (
                    not one_shot(c.service)
                    and (c.state != "running" or c.health not in ("", "healthy"))
                )
            ]
            if containers and not pending:
                return
            if time.monotonic() > deadline:
                raise ComposeError(
                    f"not ready after {timeout_seconds}s: {pending}\n{self.diagnostics()}"
                )
            time.sleep(1)

    def down(self) -> None:
        self.run(
            "down", "-v", "--remove-orphans", "--timeout", "10", profiles=ALL_PROFILES, check=False
        )

    def diagnostics(self) -> str:
        states = self.run("ps", "-a", profiles=ALL_PROFILES, check=False).stdout
        logs = self.run("logs", "--no-color", "--tail", "40", profiles=ALL_PROFILES, check=False)
        return f"{states}\n{logs.stdout[-6000:]}"

    def containers(self) -> list[Container]:
        output = self.run("ps", "-a", "--format", "json", profiles=ALL_PROFILES).stdout.strip()
        if not output:
            return []
        rows: list[dict[str, Any]]
        if output.startswith("["):
            rows = json.loads(output)
        else:
            rows = [json.loads(line) for line in output.splitlines() if line.strip()]
        return [
            Container(
                id=str(row["ID"]),
                name=str(row["Name"]),
                service=str(row["Service"]),
                state=str(row["State"]),
                health=str(row.get("Health") or ""),
                exit_code=int(row.get("ExitCode") or 0),
            )
            for row in rows
        ]

    def running(self) -> dict[str, Container]:
        return {c.service: c for c in self.containers() if c.state == "running"}

    def inspect(self, container_ids: Iterable[str]) -> list[dict[str, Any]]:
        ids = list(container_ids)
        if not ids:
            return []
        output = subprocess.run(
            ["docker", "inspect", *ids], capture_output=True, text=True, check=True
        ).stdout
        details: list[dict[str, Any]] = json.loads(output)
        return details

    def started_at(self) -> dict[str, tuple[str, str]]:
        """service -> (container id, start time) for every running container."""
        running = self.running()
        by_id = {item["Id"][:12]: item for item in self.inspect(c.id for c in running.values())}
        return {
            service: (container.id, str(by_id[container.id[:12]]["State"]["StartedAt"]))
            for service, container in running.items()
        }

    def exec(
        self, service: str, *command: str, check: bool = True
    ) -> subprocess.CompletedProcess[str]:
        return self.run("exec", "-T", service, *command, profiles=ALL_PROFILES, check=check)

    def wait_healthy(self, service: str, timeout_seconds: float = 120) -> Container:
        deadline = time.monotonic() + timeout_seconds
        while True:
            container = self.running().get(service)
            if container is not None and container.health in ("", "healthy"):
                return container
            if time.monotonic() > deadline:
                raise ComposeError(
                    f"{service} not healthy after {timeout_seconds}s\n{self.diagnostics()}"
                )
            time.sleep(1)
