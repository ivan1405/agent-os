from typing import Any
from uuid import UUID

import pytest

from agentos_studio.domain.definition import (
    Catalog,
    Problem,
    credential_problems,
    etag,
    parse_if_match,
    publish_problems,
    registration_body,
    save_problems,
    version_body,
)
from tests.integration.harness import DRAFT

CATALOG = Catalog(providers=("local", "openai"), tools=("catalog.search",))
COMPLETE: dict[str, Any] = {**DRAFT, "visibility": "tenant"}
TENANT = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
USER = UUID("a1000000-0000-4000-8000-000000000002")
DRAFT_ID = UUID("d0000000-0000-4000-8000-000000000001")


def test_complete_draft_has_no_problems() -> None:
    assert publish_problems(COMPLETE, CATALOG) == []


def test_bare_draft_lists_every_missing_field() -> None:
    assert publish_problems({"name": "Half done"}, CATALOG) == [
        Problem("description", "required"),
        Problem("instructions", "required"),
        Problem("model", "required"),
        Problem("input_schema", "required"),
    ]


@pytest.mark.parametrize(
    ("model", "expected"),
    [
        (
            {"provider": "azure", "model": "gpt"},
            [Problem("model.provider", "unsupported_provider")],
        ),
        ({"provider": "local", "model": "gpt-4o"}, [Problem("model.model", "unknown_model")]),
        ({"provider": "openai", "model": "bad name"}, [Problem("model.model", "invalid")]),
        (
            {
                "provider": "local",
                "model": "sim-small",
                "parameters": {
                    "temperature": 2.5,
                    "max_output_tokens": 1.5,
                    "timeout_ms": True,
                    "top_k": 3,
                },
            },
            [
                Problem("model.parameters.temperature", "out_of_range"),
                Problem("model.parameters.max_output_tokens", "out_of_range"),
                Problem("model.parameters.timeout_ms", "out_of_range"),
                Problem("model.parameters.top_k", "unknown_parameter"),
            ],
        ),
        ({"provider": "openai", "model": "gpt-4o-mini", "parameters": {"temperature": 0.2}}, []),
    ],
)
def test_model_rules(model: dict[str, Any], expected: list[Problem]) -> None:
    assert publish_problems({**COMPLETE, "model": model}, CATALOG) == expected


def test_tools_must_be_approved_and_unique() -> None:
    content = {**COMPLETE, "tools": ["catalog.search", "shell.exec", "catalog.search"]}
    assert publish_problems(content, CATALOG) == [
        Problem("tools[1]", "tool_not_approved"),
        Problem("tools", "duplicate"),
    ]


@pytest.mark.parametrize(
    ("changes", "expected"),
    [
        ({"input_schema": {"type": 7}}, [Problem("input_schema", "invalid_schema")]),
        ({"input_schema": {"type": "array"}}, [Problem("input_schema.type", "must_be_object")]),
        (
            {"test_inputs": [{"text": "Hotel 80.00"}, {"text": 3}, {}]},
            [
                Problem("test_inputs[1]", "does_not_match_input_schema"),
                Problem("test_inputs[2]", "does_not_match_input_schema"),
            ],
        ),
    ],
)
def test_input_schema_rules(changes: dict[str, Any], expected: list[Problem]) -> None:
    assert publish_problems({**COMPLETE, **changes}, CATALOG) == expected


def test_credentials_are_found_by_value_and_parameter_name_without_echoing_them() -> None:
    secret = "sk-synthetic" + "0123456789abcdef"
    content = {
        **COMPLETE,
        "instructions": f"Call the API with {secret}.",
        "model": {"provider": "openai", "model": "gpt-4o-mini", "parameters": {"api_key": "x"}},
        "test_inputs": [{"text": "AKIA" + "ABCDEFGHIJKLMNOP"}],
    }
    problems = credential_problems(content)
    assert problems == [
        Problem("instructions", "credential_not_allowed"),
        Problem("test_inputs[0].text", "credential_not_allowed"),
        Problem("model.parameters.api_key", "credential_not_allowed"),
    ]
    assert secret not in repr(problems)


def test_private_keys_and_password_assignments_are_credentials() -> None:
    content = {
        **COMPLETE,
        "description": "password = " + "synthetic-not-real",
        "instructions": "-----BEGIN " + "PRIVATE KEY-----\nMIIB\n-----END PRIVATE KEY-----",
    }
    assert credential_problems(content) == [
        Problem("description", "credential_not_allowed"),
        Problem("instructions", "credential_not_allowed"),
    ]


def test_ordinary_words_about_secrets_are_not_credentials() -> None:
    content = {
        **COMPLETE,
        "description": "Token usage is reported per run.",
        "instructions": "Explain how to reset a password; never ask for a secret key.",
    }
    assert credential_problems(content) == []


def test_oversized_input_schema_cannot_be_saved() -> None:
    schema = {"type": "object", "description": "x" * 33_000}
    assert save_problems({**COMPLETE, "input_schema": schema}) == [
        Problem("input_schema", "too_large")
    ]


def test_registry_bodies_follow_the_registry_contract() -> None:
    assert registration_body(TENANT, USER, COMPLETE) == {
        "tenant_id": "0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01",
        "owner_id": "a1000000-0000-4000-8000-000000000002",
        "created_by": "a1000000-0000-4000-8000-000000000002",
        "name": "Expense categorizer",
        "description": "Synthetic native agent for tests.",
        "tags": [],
        "capabilities": [],
        "visibility": "tenant",
    }
    assert version_body(TENANT, USER, "builder", DRAFT_ID, 3, COMPLETE) == {
        "tenant_id": "0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01",
        "published_by": "a1000000-0000-4000-8000-000000000002",
        "published_by_role": "builder",
        "snapshot": {
            "instructions": "Answer with the expense category of the receipt.",
            "model": {
                "provider": "local",
                "name": "deterministic",
                "parameters": {"max_output_tokens": 256},
            },
            "tools": ["catalog.search"],
            "input_schema": {
                "type": "object",
                "required": ["text"],
                "properties": {"text": {"type": "string"}},
            },
            "pricing_ref": None,
            "capabilities": [],
        },
        "source_ref": {"draft_id": "d0000000-0000-4000-8000-000000000001", "draft_revision": 3},
    }


@pytest.mark.parametrize(
    ("header", "expected"),
    [
        ('"3"', frozenset({3})),
        ('W/"3"', frozenset()),
        ('"2", "3"', frozenset({2, 3})),
        ("*", None),
        ("3", frozenset()),
        ('"abc"', frozenset()),
    ],
)
def test_if_match(header: str, expected: frozenset[int] | None) -> None:
    assert parse_if_match(header) == expected


def test_etag_is_the_quoted_revision() -> None:
    assert etag(7) == '"7"'


@pytest.mark.parametrize(
    ("name", "flagged"),
    [
        ("api_key", True),
        ("client-secret", True),
        ("token", True),
        ("x_auth_token", True),
        ("Authorization", True),
        ("max_output_tokens", False),
        ("temperature", False),
    ],
)
def test_parameter_names_that_hold_credentials(name: str, flagged: bool) -> None:
    content = {**COMPLETE, "model": {"provider": "openai", "model": "m", "parameters": {name: 1}}}
    expected = [Problem(f"model.parameters.{name}", "credential_not_allowed")] if flagged else []
    assert credential_problems(content) == expected
