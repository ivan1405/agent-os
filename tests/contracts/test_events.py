"""Event schemas, their examples and their compatibility with the base branch."""

import copy
import json
import os
from pathlib import Path
from typing import Any

import pytest
from agentos_messaging import EventEnvelope
from jsonschema import Draft202012Validator

from agentos_tests.compat import _git, baseline_commit, breaking_changes, file_at
from agentos_tests.repo import KNOWN_MODULES, REPO_ROOT, EventContract, event_contracts, read_json
from agentos_tests.rules import CONTENT_PROPERTY_NAMES, is_money_name
from agentos_tests.schemas import declared_types, event_errors, validator, walk_properties

CONTRACTS = event_contracts()
EXAMPLES = [(contract, path) for contract in CONTRACTS for path in contract.examples]
ENVELOPE = read_json(REPO_ROOT / "contracts/events/envelope/v1/schema.json")
BASE_REF = os.environ.get("AGENTOS_TEST_BASE_REF", "origin/integration")
by_ref = pytest.mark.parametrize("contract", CONTRACTS, ids=lambda contract: contract.ref)
by_example = pytest.mark.parametrize(
    ("contract", "path"), EXAMPLES, ids=[f"{c.ref}/{p.name}" for c, p in EXAMPLES]
)


def _data_schema(contract: EventContract) -> dict[str, Any]:
    data: dict[str, Any] = contract.schema()["properties"]["data"]
    return data


def _keys(value: Any) -> set[str]:
    if isinstance(value, dict):
        return set(value) | {key for item in value.values() for key in _keys(item)}
    if isinstance(value, list):
        return {key for item in value for key in _keys(item)}
    return set()


def test_contracts_exist() -> None:
    assert len(CONTRACTS) >= 8
    assert EXAMPLES, "every event contract needs at least one example"


@by_ref
def test_schema_is_valid_draft_2020_12(contract: EventContract) -> None:
    Draft202012Validator.check_schema(contract.schema())


@by_ref
def test_schema_identity_matches_its_location(contract: EventContract) -> None:
    schema = contract.schema()
    assert schema["$id"] == (
        f"https://agent-os.local/contracts/events/{contract.type}/v{contract.major}/schema.json"
    )
    assert schema["x-subject"] == f"events.{contract.ref}"
    assert schema["allOf"] == [{"$ref": "../../envelope/v1/schema.json"}]
    assert schema["properties"]["type"] == {"const": contract.type}
    assert schema["properties"]["version"] == {"const": contract.major}


@by_ref
def test_owners_and_consumers_are_known_modules(contract: EventContract) -> None:
    assert contract.owners(), "x-owner names the publishing module(s)"
    named = contract.owners() + contract.consumers()
    assert [module for module in named if module not in KNOWN_MODULES] == []
    assert set(contract.owners()).isdisjoint(contract.consumers())


@by_ref
def test_payload_declares_no_content_fields(contract: EventContract) -> None:
    content = [
        path
        for path, name, _ in walk_properties(_data_schema(contract))
        if name in CONTENT_PROPERTY_NAMES
    ]
    assert content == []


@by_ref
def test_money_is_a_decimal_string(contract: EventContract) -> None:
    floats = [
        path
        for path, name, sub in walk_properties(_data_schema(contract))
        if is_money_name(name) and declared_types(sub) & {"number", "integer"}
    ]
    assert floats == []


@by_ref
def test_payload_is_closed_and_enforces_required_fields(contract: EventContract) -> None:
    data = _data_schema(contract)
    assert data["additionalProperties"] is False
    example = read_json(contract.examples[0])
    extra = copy.deepcopy(example)
    extra["data"]["unexpected_field"] = "x"
    assert event_errors(contract, extra) == [
        "data: Additional properties are not allowed ('unexpected_field' was unexpected)"
    ]
    first_required = data["required"][0]
    missing = copy.deepcopy(example)
    del missing["data"][first_required]
    assert event_errors(contract, missing) == [f"data: '{first_required}' is a required property"]


@by_example
def test_example_is_valid_against_its_schema(contract: EventContract, path: Path) -> None:
    assert event_errors(contract, read_json(path)) == []


@by_example
def test_example_is_an_envelope_the_shared_package_accepts(
    contract: EventContract, path: Path
) -> None:
    payload = read_json(path)
    assert [error.message for error in validator(ENVELOPE).iter_errors(payload)] == []
    envelope = EventEnvelope.model_validate(payload)
    assert (envelope.ref, envelope.subject) == (contract.ref, f"events.{contract.ref}")
    assert envelope.producer in contract.owners()


@by_example
def test_example_carries_no_content(contract: EventContract, path: Path) -> None:
    assert sorted(_keys(read_json(path)["data"]) & CONTENT_PROPERTY_NAMES) == []


def _base() -> str:
    base = baseline_commit(BASE_REF)
    if base is None:
        pytest.skip(
            f"base ref {BASE_REF} is not available; fetch it (CI: actions/checkout fetch-depth: 0) "
            "or set AGENTOS_TEST_BASE_REF"
        )
    return base


@by_ref
def test_schema_is_backward_compatible_with_base(contract: EventContract) -> None:
    relative = contract.schema_path.relative_to(REPO_ROOT).as_posix()
    old = file_at(_base(), relative)
    if old is None:
        pytest.skip(f"{relative} is new on this branch; nothing to compare")
    assert breaking_changes(json.loads(old), contract.schema()) == []


def test_no_published_event_version_was_removed() -> None:
    listing = _git("ls-tree", "-r", "--name-only", _base(), "contracts/events") or ""
    published = [line for line in listing.splitlines() if line.endswith("/schema.json")]
    assert published, f"{BASE_REF} has event schemas"
    assert [path for path in published if not (REPO_ROOT / path).is_file()] == []
