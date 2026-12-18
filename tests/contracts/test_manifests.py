"""Every module.yaml is valid, consistent with its siblings, the event contracts and the catalog."""

import pytest

from agentos_tests.manifests import (
    catalog_problems,
    cross_module_problems,
    manifest_problems,
    project_file_problems,
    schema_errors,
    unpublished_owned_events,
)
from agentos_tests.params import each
from agentos_tests.repo import REPO_ROOT, Module, event_contracts, load_modules, read_json

MODULES = load_modules()
EVENTS = {contract.ref: contract for contract in event_contracts()}
CATALOG_PATH = REPO_ROOT / "contracts/modules/catalog.json"
CATALOG = read_json(CATALOG_PATH) if CATALOG_PATH.is_file() else None
NO_CATALOG = (
    "contracts/modules/catalog.json is missing; the lead generates it (integration@194f7bc)"
)
NO_MODULES = "no <module>/module.yaml on this branch yet; manifests arrive with workstreams A-G"
PER_MODULE = each(MODULES, lambda module: module.id, NO_MODULES)


@pytest.mark.parametrize("module", PER_MODULE)
def test_manifest_matches_module_schema(module: Module) -> None:
    assert schema_errors(module.manifest) == []


@pytest.mark.parametrize("module", PER_MODULE)
def test_manifest_follows_repository_rules(module: Module) -> None:
    assert manifest_problems(module, MODULES, EVENTS) == []


@pytest.mark.parametrize("module", PER_MODULE)
def test_module_has_required_project_files(module: Module) -> None:
    assert project_file_problems(module) == []


@pytest.mark.parametrize("module", PER_MODULE)
def test_catalog_entry_matches_manifest(module: Module) -> None:
    if CATALOG is None:
        pytest.skip(NO_CATALOG)
    entries = {entry["id"]: entry for entry in CATALOG["modules"]}
    if module.id not in entries:
        pytest.skip(
            f"contracts/modules/catalog.json has no {module.id} entry yet; "
            "the lead regenerates it with `make catalog` when merging"
        )
    assert entries[module.id] == module.manifest


@pytest.mark.skipif(not MODULES, reason=NO_MODULES)
def test_routes_and_ui_features_are_claimed_once() -> None:
    assert cross_module_problems(MODULES) == []


@pytest.mark.skipif(not MODULES, reason=NO_MODULES)
def test_event_owners_on_this_branch_publish_their_events() -> None:
    assert unpublished_owned_events(MODULES, EVENTS) == []


@pytest.mark.skipif(CATALOG is None, reason=NO_CATALOG)
def test_catalog_has_no_entries_without_a_manifest() -> None:
    assert CATALOG is not None
    assert CATALOG["schema_version"] == 1
    assert catalog_problems(CATALOG, MODULES) == []
