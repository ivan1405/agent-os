"""Module manifests agree with the assembled Compose model (AGENTS.md "Docker and Compose")."""

from typing import Any

import pytest

from agentos_tests.compose_checks import global_compose_problems, module_compose_problems
from agentos_tests.params import each
from agentos_tests.repo import INFRASTRUCTURE_SERVICES, REPO_ROOT, Module, load_modules
from agentos_tests.skips import compose_includes, missing_includes

MODULES = load_modules()
NO_MODULES = "no <module>/module.yaml on this branch yet; manifests arrive with workstreams A-G"


@pytest.mark.parametrize("module", each(MODULES, lambda module: module.id, NO_MODULES))
def test_module_services_follow_compose_rules(
    module: Module, compose_model: dict[str, Any]
) -> None:
    reason = missing_includes((module.id,))
    if reason:
        pytest.skip(reason)
    assert module_compose_problems(compose_model, module) == []


def test_every_service_belongs_to_infrastructure_or_a_module(compose_model: dict[str, Any]) -> None:
    frontend = (REPO_ROOT / "frontend/package.json").is_file()
    assert global_compose_problems(compose_model, MODULES, frontend=frontend) == []


def test_infrastructure_services_are_declared_once_in_core(compose_model: dict[str, Any]) -> None:
    services = compose_model["services"]
    assert sorted(name for name in services if name in INFRASTRUCTURE_SERVICES) == [
        "nats",
        "nats-provision",
        "postgres",
        "postgres-provision",
        "secrets-init",
    ]
    assert {name: services[name].get("profiles") for name in INFRASTRUCTURE_SERVICES} == {
        name: None for name in INFRASTRUCTURE_SERVICES
    }
    assert sorted(compose_model["volumes"]) == ["nats-data", "postgres-data", "secrets"]


@pytest.mark.skipif(
    not (REPO_ROOT / "compose.yaml").is_file(),
    reason="root compose.yaml is not on this branch (lead, integration@194f7bc)",
)
def test_root_compose_includes_only_existing_files() -> None:
    included = compose_includes()
    assert "infrastructure/compose.yaml" in included
    assert [path for path in included if not (REPO_ROOT / path).is_file()] == []
