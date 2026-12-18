"""OpenAPI contracts parse, follow repository rules and stay compatible with the base branch."""

import os
from pathlib import Path

import pytest
import yaml

from agentos_tests import openapi
from agentos_tests.compat import baseline_commit, file_at
from agentos_tests.params import each
from agentos_tests.repo import KNOWN_MODULES, REPO_ROOT, load_modules, module_ids, openapi_contracts

SPECS = openapi_contracts()
COMMON = REPO_ROOT / "contracts/http/common/v1/components.yaml"
BASE_REF = os.environ.get("AGENTOS_TEST_BASE_REF", "origin/integration")
NO_SPECS = "no contracts/http/<module>/v1/openapi.yaml on this branch yet; contracts arrive with workstreams A-G"
PER_SPEC = each(SPECS, lambda path: path.parts[-3], NO_SPECS)
ROUTES = {
    module.id: [str(route["prefix"]) for route in module.manifest.get("routes") or []]
    for module in load_modules()
}
# The gateway serves these itself; its manifest claims no routes so they cannot overlap identity's /api/v1/me.
ROUTES["api-gateway"] = ["/api/v1/me/capabilities"]


def test_common_components_are_valid_openapi() -> None:
    openapi.validate_file(COMMON)
    schemas = openapi.load(COMMON)["components"]["schemas"]
    assert schemas["Error"]["required"] == ["error"]
    assert schemas["Error"]["properties"]["error"]["required"] == [
        "code",
        "message",
        "correlation_id",
    ]


@pytest.mark.parametrize("path", PER_SPEC)
def test_contract_is_valid_openapi(path: Path) -> None:
    openapi.validate_file(path)


@pytest.mark.parametrize("path", PER_SPEC)
def test_contract_names_a_module(path: Path) -> None:
    module_id = path.parts[-3]
    assert module_id in KNOWN_MODULES or module_id in module_ids()
    assert path.parent.name == "v1" or path.parent.name.startswith("v")


@pytest.mark.parametrize("path", PER_SPEC)
def test_contract_follows_repository_rules(path: Path) -> None:
    assert openapi.lint(openapi.load(path), ROUTES.get(path.parts[-3])) == []


@pytest.mark.parametrize("path", PER_SPEC)
def test_contract_is_backward_compatible_with_base(path: Path) -> None:
    base = baseline_commit(BASE_REF)
    if base is None:
        pytest.skip(f"base ref {BASE_REF} is not available; fetch it or set AGENTOS_TEST_BASE_REF")
    relative = path.relative_to(REPO_ROOT).as_posix()
    old = file_at(base, relative)
    if old is None:
        pytest.skip(f"{relative} is new on this branch; nothing to compare")
    assert openapi.breaking(yaml.safe_load(old), openapi.load(path)) == []
