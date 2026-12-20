from pathlib import Path
from uuid import UUID

import pytest

from agentos_ingestion.config import ConfigError, load_settings, parse_roots

TENANT = "0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01"


def test_default_settings_expose_no_sample_roots() -> None:
    assert load_settings({"AGENTOS_INGESTION_FIXTURES_DIR": "/app/fixtures"}).roots == ()


@pytest.mark.parametrize("mode", ["on", "auto"])
def test_sample_roots_are_opt_in(mode: str) -> None:
    settings = load_settings(
        {"AGENTOS_INGESTION_FIXTURES_DIR": "/app/fixtures", "AGENTOS_INGESTION_FIXTURES": mode}
    )
    assert [(r.name, r.kind, r.path, r.fixtures) for r in settings.roots] == [
        ("fixtures-claude-code", "claude_code", Path("/app/fixtures/claude_code"), True),
        ("fixtures-codex", "codex", Path("/app/fixtures/codex"), True),
    ]


def test_real_roots_are_explicit_and_tenant_bound() -> None:
    settings = load_settings(
        {
            "AGENTOS_INGESTION_FIXTURES": "off",
            "AGENTOS_INGESTION_ROOTS": (
                f'[{{"name":"claude-code","kind":"claude_code","path":"/sources/claude-code","tenants":["{TENANT}"]}}]'
            ),
        }
    )
    (root,) = settings.roots
    assert (root.name, root.path, root.fixtures) == (
        "claude-code",
        Path("/sources/claude-code"),
        False,
    )
    assert root.authorizes(UUID(TENANT)) is True
    assert root.authorizes(UUID("6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02")) is False


def test_connected_tool_folders_replace_the_sample_fixtures_unless_they_are_forced_on() -> None:
    real = {
        "AGENTOS_INGESTION_FIXTURES_DIR": "/app/fixtures",
        "AGENTOS_INGESTION_CLAUDE_CODE_ROOT": "/sources/claude-code",
        "AGENTOS_INGESTION_SOURCE_TENANTS": TENANT,
    }
    assert [r.name for r in load_settings(real).roots] == ["claude-code"]
    assert [
        r.name for r in load_settings({**real, "AGENTOS_INGESTION_FIXTURES": "auto"}).roots
    ] == ["claude-code"]
    assert [r.name for r in load_settings({**real, "AGENTOS_INGESTION_FIXTURES": "on"}).roots] == [
        "fixtures-claude-code",
        "fixtures-codex",
        "claude-code",
    ]


def test_the_sample_data_switch_offers_the_sample_roots_unless_fixtures_say_otherwise() -> None:
    base = {"AGENTOS_INGESTION_FIXTURES_DIR": "/app/fixtures", "AGENTOS_SAMPLE_DATA": "on"}
    assert [r.name for r in load_settings(base).roots] == ["fixtures-claude-code", "fixtures-codex"]
    assert load_settings({**base, "AGENTOS_INGESTION_FIXTURES": "off"}).roots == ()
    with pytest.raises(ConfigError, match="AGENTOS_SAMPLE_DATA"):
        load_settings({"AGENTOS_SAMPLE_DATA": "yes"})


def test_fixture_switch_rejects_unknown_values() -> None:
    with pytest.raises(ConfigError):
        load_settings({"AGENTOS_INGESTION_FIXTURES": "yes"})


@pytest.mark.parametrize(
    "raw",
    [
        "{}",
        "not json",
        '[{"name":"a","kind":"cursor","path":"/x"}]',
        '[{"name":"a","kind":"codex","path":"relative"}]',
        '[{"name":"fixtures-x","kind":"codex","path":"/x"}]',
        '[{"name":"a","kind":"codex","path":"/x","tenants":[]}]',
        '[{"name":"a","kind":"codex","path":"/x","tenants":["nope"]}]',
        '[{"name":"a","kind":"codex","path":"/x"},{"name":"a","kind":"codex","path":"/y"}]',
    ],
)
def test_invalid_root_configuration_is_refused(raw: str) -> None:
    with pytest.raises(ConfigError):
        parse_roots(raw)


OTHER = "6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02"


def test_tool_folders_become_roots_for_the_source_tenants() -> None:
    settings = load_settings(
        {
            "AGENTOS_INGESTION_FIXTURES": "off",
            "AGENTOS_INGESTION_CLAUDE_CODE_ROOT": "/sources/claude-code",
            "AGENTOS_INGESTION_CODEX_ROOT": "/sources/codex",
            "AGENTOS_INGESTION_COPILOT_ROOT": "/sources/copilot",
            "AGENTOS_INGESTION_SOURCE_TENANTS": f"{TENANT}, {OTHER}",
        }
    )
    tenants = frozenset({UUID(TENANT), UUID(OTHER)})
    assert [(r.name, r.kind, r.path, r.tenants, r.fixtures) for r in settings.roots] == [
        ("claude-code", "claude_code", Path("/sources/claude-code"), tenants, False),
        ("codex", "codex", Path("/sources/codex"), tenants, False),
        ("copilot", "copilot", Path("/sources/copilot"), tenants, False),
    ]
    assert settings.source_poll_seconds == 60


@pytest.mark.parametrize(
    "extra",
    [
        {},
        {"AGENTOS_INGESTION_SOURCE_TENANTS": "nope"},
        {"AGENTOS_INGESTION_SOURCE_TENANTS": TENANT, "AGENTOS_INGESTION_CODEX_ROOT": "codex"},
        {
            "AGENTOS_INGESTION_SOURCE_TENANTS": TENANT,
            "AGENTOS_INGESTION_ROOTS": '[{"name":"codex","kind":"codex","path":"/x"}]',
        },
    ],
)
def test_invalid_tool_folders_are_refused(extra: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        load_settings({"AGENTOS_INGESTION_CODEX_ROOT": "/sources/codex", **extra})


def test_tool_folders_are_owned_by_the_configured_user() -> None:
    env = {
        "AGENTOS_INGESTION_FIXTURES": "off",
        "AGENTOS_INGESTION_CODEX_ROOT": "/sources/codex",
        "AGENTOS_INGESTION_SOURCE_TENANTS": TENANT,
    }
    assert [r.owner for r in load_settings(env).roots] == [None]
    by_id = {**env, "AGENTOS_INGESTION_SOURCE_OWNER": "A1000000-0000-4000-8000-000000000001"}
    assert [r.owner for r in load_settings(by_id).roots] == ["a1000000-0000-4000-8000-000000000001"]
    by_email = {**env, "AGENTOS_INGESTION_SOURCE_OWNER": "Dev@AgentOS.local"}
    assert [r.owner for r in load_settings(by_email).roots] == [
        "e81f6b65-e727-5b6a-942f-2e40c635870b"
    ]
    with pytest.raises(ConfigError):
        load_settings({**env, "AGENTOS_INGESTION_SOURCE_OWNER": "not an owner"})
