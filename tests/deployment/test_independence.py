"""Progressive release, single-service restart and database isolation (brief section 9)."""

import json
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from agentos_tests.compose import ComposeProject
from agentos_tests.gateway import eventually
from agentos_tests.params import each
from agentos_tests.repo import load_modules
from agentos_tests.topology import included, module_services

pytestmark = [pytest.mark.slow, pytest.mark.requires_stack]
MODULES = load_modules()
# (service, profiles that enable it): optional modules boot with their own profile.
RESTARTABLE = [
    ("nats", ()),
    *(
        (module.id, () if module.manifest["kind"] == "core" else (str(module.manifest["profile"]),))
        for module in included(MODULES)
    ),
]

PROBE = """
import json, psycopg
from pathlib import Path
results = {}
for role, database in [("registry", "registry"), ("registry", "finops"), ("registry", "postgres"),
                       ("finops", "finops"), ("finops", "registry")]:
    password = Path(f"/secrets/{role}/db_password").read_text().strip()
    try:
        with psycopg.connect(host="postgres", dbname=database, user=role, password=password,
                             connect_timeout=5) as conn:
            results[f"{role}->{database}"] = conn.execute("select current_user").fetchone()[0]
    except psycopg.Error as exc:
        denied = "permission denied for database" in str(exc)
        results[f"{role}->{database}"] = "denied" if denied else type(exc).__name__
print(json.dumps(results))
"""


@pytest.mark.requires_modules("ingestion", "finops")
def test_progressive_release_adds_finops_without_touching_the_running_stack(
    stack: Callable[..., ComposeProject],
) -> None:
    project = stack()
    project.build(("ingestion", "finops"))
    project.up(("ingestion",), build=False)
    before = project.started_at()
    existing = {container.service: container.id for container in project.containers()}

    project.up(("ingestion", "finops"), build=False)

    after = project.started_at()
    assert {service: after[service] for service in before} == before
    created = {c.service for c in project.containers() if existing.get(c.service) != c.id}
    finops = next(module for module in MODULES if module.id == "finops")
    assert created == module_services(finops)
    assert "finops" in after


def nats_monitor(project: ComposeProject, endpoint: str) -> dict[str, Any]:
    result = project.run("exec", "-T", "nats", "wget", "-qO-", f"http://127.0.0.1:8222/{endpoint}")
    data: dict[str, Any] = json.loads(result.stdout)
    return data


def broker_clients(project: ComposeProject, user: str) -> tuple[list[str], list[str]]:
    """(client IPs authenticated as the broker user, that module's durable consumers)."""
    connections = nats_monitor(project, "connz?auth=true").get("connections") or []
    ips = sorted(str(c["ip"]) for c in connections if c.get("authorized_user") == user)
    accounts = nats_monitor(project, "jsz?consumers=true").get("account_details") or []
    consumers = sorted(
        str(consumer["name"])
        for account in accounts
        for stream in account.get("stream_detail") or []
        for consumer in stream.get("consumer_detail") or []
        if str(consumer["name"]).startswith(f"{user}__")
    )
    return ips, consumers


def container_ip(project: ComposeProject, service: str) -> str:
    container = next(c for c in project.containers() if c.service == service)
    networks = project.inspect([container.id])[0]["NetworkSettings"]["Networks"]
    return str(next(iter(networks.values()))["IPAddress"])


@pytest.mark.requires_modules("governance")
def test_adding_a_profile_to_running_core_creates_only_its_containers(
    stack: Callable[..., ComposeProject],
) -> None:
    governance = next(module for module in MODULES if module.id == "governance")
    project = stack()
    project.build(("governance",))
    project.up(build=False)
    existing = {container.service: container.id for container in project.containers()}
    running = project.started_at()
    assert broker_clients(project, "governance") == ([], [])

    project.up(("governance",), build=False)

    now = {container.service: container.id for container in project.containers()}
    assert {service: now.get(service) for service in existing} == existing
    assert sorted(set(now) - set(existing)) == sorted(module_services(governance))
    assert {service: project.started_at()[service] for service in running} == running

    def worker_connected() -> tuple[list[str], list[str]] | None:
        ips, consumers = broker_clients(project, "governance")
        return (ips, consumers) if len(consumers) == 2 else None

    ips, consumers = eventually(worker_connected, within=90)
    assert container_ip(project, "governance-worker") in ips
    assert consumers == [
        "governance__agent_version_published_v1",
        "governance__evaluation_completed_v1",
    ]


@pytest.mark.parametrize(
    "target", each(RESTARTABLE, lambda item: item[0], "no restartable service")
)
def test_one_service_restarts_alone(
    stack: Callable[..., ComposeProject], target: tuple[str, tuple[str, ...]]
) -> None:
    service, profiles = target
    project = stack()
    project.up(profiles)
    before = project.started_at()
    project.up(profiles, services=(service,), no_deps=True, force_recreate=True)
    after = project.started_at()
    assert after[service][0] != before[service][0], f"{service} got a new container"
    unrelated = sorted(set(before) - {service})
    assert {s: after[s] for s in unrelated} == {s: before[s] for s in unrelated}
    assert project.wait_healthy(service).health in ("healthy", "")


def test_database_roles_cannot_connect_to_other_modules_databases(
    stack: Callable[..., ComposeProject], synthetic_catalog_files: list[Path]
) -> None:
    project = stack(files=synthetic_catalog_files)
    project.up(services=("postgres",))
    project.run("run", "--rm", "-T", "postgres-provision", timeout=600)
    probe = project.run(
        "run",
        "--rm",
        "-T",
        "--no-deps",
        "--entrypoint",
        "python",
        "postgres-provision",
        "-c",
        PROBE,
    )
    assert json.loads(probe.stdout.strip().splitlines()[-1]) == {
        "registry->registry": "registry",
        "registry->finops": "denied",
        "registry->postgres": "denied",
        "finops->finops": "finops",
        "finops->registry": "denied",
    }
