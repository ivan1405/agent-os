"""`docker compose config` for Core, each optional profile with Core, and all profiles (brief 3.5)."""

import shutil

import pytest

from agentos_tests.compose import ALL_PROFILES, ComposeProject
from agentos_tests.params import each
from agentos_tests.repo import INFRASTRUCTURE_SERVICES, REPO_ROOT, Module, load_modules
from agentos_tests.skips import missing_includes
from agentos_tests.topology import expected_services, module_services

pytestmark = pytest.mark.skipif(
    shutil.which("docker") is None, reason="needs the docker CLI with Compose 2.30+"
)
MODULES = load_modules()
OPTIONAL = [module for module in MODULES if module.manifest["kind"] == "optional"]
NO_OPTIONAL = "no optional <module>/module.yaml on this branch yet (workstreams B-G)"


@pytest.fixture(scope="module")
def project() -> ComposeProject:
    return ComposeProject.isolated("deployment-config")


def test_core_renders_infrastructure_and_core_modules_only(project: ComposeProject) -> None:
    services = project.services()
    assert sorted(services & set(INFRASTRUCTURE_SERVICES)) == [
        "nats",
        "nats-provision",
        "postgres",
        "postgres-provision",
        "secrets-init",
    ]
    assert services == expected_services(MODULES)


@pytest.mark.parametrize("module", each(OPTIONAL, lambda module: module.id, NO_OPTIONAL))
def test_each_optional_profile_adds_only_its_own_services(
    project: ComposeProject, module: Module
) -> None:
    reason = missing_includes((module.id,))
    if reason:
        pytest.skip(reason)
    profile = str(module.manifest["profile"])
    assert project.services((profile,)) - project.services() == module_services(module)


def test_all_profiles_render_every_included_module(project: ComposeProject) -> None:
    assert project.services(ALL_PROFILES) == expected_services(MODULES, ALL_PROFILES)


def test_projects_are_isolated_by_unique_names() -> None:
    first, second = ComposeProject.isolated("deployment"), ComposeProject.isolated("deployment")
    assert first.name != second.name
    assert [first.name[:23], second.name[:23]] == ["agentos-test-deployment"] * 2
    assert first.config()["name"] == first.name


def test_only_the_gateway_publishes_host_ports_and_only_on_loopback(
    project: ComposeProject,
) -> None:
    published = {
        name: sorted(
            (str(port.get("host_ip")), str(port.get("published"))) for port in service["ports"]
        )
        for name, service in project.config(ALL_PROFILES)["services"].items()
        if service.get("ports")
    }
    assert set(published) <= {"api-gateway"}
    assert [
        binding
        for bindings in published.values()
        for binding in bindings
        if binding[0] != "127.0.0.1"
    ] == []


def test_test_overlay_binds_the_gateway_to_the_configured_loopback_port() -> None:
    if not (REPO_ROOT / "compose.test.yaml").is_file():
        pytest.skip(
            "compose.test.yaml is lead-owned and not on this branch yet (see Contract requests)"
        )
    reason = missing_includes(("api-gateway",))
    if reason:
        pytest.skip(reason)
    project = ComposeProject.isolated("deployment-config")
    gateway = project.config(ALL_PROFILES)["services"]["api-gateway"]
    assert [
        (port["host_ip"], str(port["published"]), port["target"]) for port in gateway["ports"]
    ] == [("127.0.0.1", str(project.http_port), 8000)]
