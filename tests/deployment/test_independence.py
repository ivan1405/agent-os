"""Progressive release, single-service restart and database isolation (brief section 9)."""

import json
from collections.abc import Callable
from pathlib import Path

import pytest

from agentos_tests.compose import ComposeProject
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
    project.up(("ingestion",))
    before = project.started_at()
    existing = {container.service: container.id for container in project.containers()}

    project.up(("ingestion", "finops"))

    after = project.started_at()
    assert {service: after[service] for service in before} == before
    created = {c.service for c in project.containers() if existing.get(c.service) != c.id}
    finops = next(module for module in MODULES if module.id == "finops")
    assert created == module_services(finops)
    assert "finops" in after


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
