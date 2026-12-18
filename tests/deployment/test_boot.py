"""Boot Core alone, each optional profile with Core, and all profiles; everything reaches readiness."""

from collections.abc import Callable, Iterable

import pytest

from agentos_tests.compose import ALL_PROFILES, ComposeProject
from agentos_tests.params import each
from agentos_tests.repo import Module, load_modules
from agentos_tests.skips import missing_includes
from agentos_tests.topology import expected_services, included, module_services, one_shot

pytestmark = [pytest.mark.slow, pytest.mark.requires_stack]
MODULES = load_modules()
OPTIONAL = [module for module in MODULES if module.manifest["kind"] == "optional"]
NO_OPTIONAL = "no optional <module>/module.yaml on this branch yet (workstreams B-G)"


def assert_ready(project: ComposeProject, profiles: Iterable[str]) -> None:
    containers = {container.service: container for container in project.containers()}
    expected = expected_services(MODULES, profiles)
    assert sorted(containers) == sorted(expected), "exactly the selected services have containers"
    jobs = sorted(service for service in expected if one_shot(service))
    assert {s: (containers[s].state, containers[s].exit_code) for s in jobs} == {
        s: ("exited", 0) for s in jobs
    }
    long_running = sorted(service for service in expected if not one_shot(service))
    assert {s: containers[s].state for s in long_running} == {s: "running" for s in long_running}
    assert [s for s in long_running if containers[s].health not in ("healthy", "")] == []
    assert (containers["postgres"].health, containers["nats"].health) == ("healthy", "healthy")


def test_core_boots_with_every_optional_container_absent(
    stack: Callable[..., ComposeProject],
) -> None:
    project = stack()
    project.up()
    assert_ready(project, ())
    optional = {service for module in OPTIONAL for service in module_services(module)}
    assert [c.service for c in project.containers() if c.service in optional] == []


@pytest.mark.parametrize("module", each(OPTIONAL, lambda module: module.id, NO_OPTIONAL))
def test_each_optional_profile_boots_with_core(
    stack: Callable[..., ComposeProject], module: Module
) -> None:
    reason = missing_includes((module.id,))
    if reason:
        pytest.skip(reason)
    profiles = (str(module.manifest["profile"]),)
    project = stack()
    project.up(profiles)
    assert_ready(project, profiles)


@pytest.mark.skipif(
    not included(OPTIONAL), reason=f"all profiles equal Core until then: {NO_OPTIONAL}"
)
def test_all_profiles_pass_readiness(stack: Callable[..., ComposeProject]) -> None:
    project = stack()
    project.up(ALL_PROFILES)
    assert_ready(project, ALL_PROFILES)
