from pathlib import Path
from uuid import UUID

import pytest

from agentos_ingestion.config import ConfigError, load_settings, parse_roots

TENANT = "0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01"


def test_default_settings_only_expose_synthetic_fixture_roots() -> None:
    settings = load_settings({"AGENTOS_INGESTION_FIXTURES_DIR": "/app/fixtures"})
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
