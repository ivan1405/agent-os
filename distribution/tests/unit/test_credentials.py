import hashlib
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from agentos_distribution.application.mcp_service import bearer_credential
from agentos_distribution.domain.credentials import (
    Credential,
    CredentialKind,
    hash_token,
    is_local_token,
    is_well_formed,
    issue_token,
)

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def credential(
    revoked_at: datetime | None = None, expires_in: timedelta = timedelta(days=1)
) -> Credential:
    return Credential(
        id=UUID("c0000000-0000-4000-8000-000000000001"),
        tenant_id=UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01"),
        name="laptop",
        kind=CredentialKind.LOCAL_TEST,
        display_prefix="aosmcp_abcdef",
        channel_id=None,
        created_by=None,
        created_at=NOW - timedelta(days=1),
        expires_at=NOW + expires_in,
        revoked_at=revoked_at,
        last_used_at=None,
    )


def test_issued_token_is_shown_once_and_stored_as_sha256() -> None:
    issued = issue_token()
    assert issued.token.startswith("aosmcp_")
    assert len(issued.token) == 50
    assert is_well_formed(issued.token)
    assert issued.display_prefix == issued.token[:13]
    assert issued.token_hash == hashlib.sha256(issued.token.encode()).hexdigest()
    assert len(issued.token_hash) == 64


def test_tokens_do_not_repeat() -> None:
    assert len({issue_token().token for _ in range(200)}) == 200


def test_hash_matches_published_sha256_vector() -> None:
    assert hash_token("abc") == "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"


@pytest.mark.parametrize(
    ("token", "local", "well_formed"),
    [
        ("aosmcp_" + "a" * 43, True, True),
        ("aosmcp_" + "a" * 42, True, False),
        ("aosmcp_" + "!" * 43, True, False),
        ("eyJhbGciOiJFZERTQSJ9.e30.sig", False, False),
    ],
)
def test_token_shape(token: str, local: bool, well_formed: bool) -> None:
    assert (is_local_token(token), is_well_formed(token)) == (local, well_formed)


def test_denial_reasons() -> None:
    assert credential().denial(NOW) is None
    assert credential(expires_in=timedelta(0)).denial(NOW) == "credential_expired"
    assert credential(revoked_at=NOW).denial(NOW) == "credential_revoked"
    assert credential(revoked_at=NOW, expires_in=-timedelta(days=1)).denial(NOW) == (
        "credential_revoked"
    )


@pytest.mark.parametrize(
    ("headers", "expected"),
    [
        ({"authorization": "Bearer aosmcp_x"}, "aosmcp_x"),
        ({"authorization": "bearer  eyJ.e30.sig "}, "eyJ.e30.sig"),
        ({"authorization": "aosmcp_bare"}, "aosmcp_bare"),
        ({"authorization": "Basic dXNlcjpwYXNz"}, None),
        ({"authorization": "Basic dXNlcjpwYXNz", "x-api-key": "aosmcp_y"}, None),
        ({"x-api-key": " aosmcp_y "}, "aosmcp_y"),
        ({}, None),
    ],
)
def test_bearer_credential_sources(headers: dict[str, str], expected: str | None) -> None:
    assert bearer_credential(headers) == expected
