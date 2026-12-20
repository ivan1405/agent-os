"""Provider sign-in: authorization URLs, code exchange, refresh and discovery against mocked providers."""

import base64
import json
import time
from pathlib import Path
from urllib.parse import parse_qs, urlsplit
from uuid import UUID

import httpx
import pytest

from agentos_ingestion.adapters.connection_secrets import ConnectionSecrets, InvalidState
from agentos_ingestion.config import ConfigError, OAuthClient, load_settings
from agentos_ingestion.connectors.oauth import (
    OAuthProviders,
    ReauthorizationRequired,
    Scope,
    SignInRejected,
    SignInUnavailable,
    pkce_challenge,
)

TENANT = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
ENTRA_TENANT = "7f3a2c1b-0000-4000-8000-000000000001"
CLIENTS = {
    "copilot_studio": OAuthClient("ms-client", "ms-secret"),
    "github_copilot": OAuthClient("gh-client", "gh-secret"),
}


def _id_token(claims: dict[str, str]) -> str:
    payload = base64.urlsafe_b64encode(json.dumps(claims).encode()).rstrip(b"=").decode()
    return f"e30.{payload}.sig"


def _form(request: httpx.Request) -> dict[str, str]:
    return {k: v[0] for k, v in parse_qs(request.content.decode()).items()}


def test_pkce_challenge_matches_rfc_7636_example() -> None:
    verifier = "dBjftJeZ4CVP-mB92K27uhbUJU1p1r_wW1gFWFOEjXk"
    assert pkce_challenge(verifier) == "E9Melhoa2OwvFrEMTJguCHaoeK1t8URWbuGJSstw-cM"


def test_state_is_bound_to_tenant_user_and_expires(monkeypatch: pytest.MonkeyPatch) -> None:
    secrets = ConnectionSecrets("test-service-key")
    state, verifier = secrets.issue_state(TENANT, "user-1", "github_copilot")
    assert verifier not in state and len(verifier) >= 43
    assert secrets.open_state(TENANT, "user-1", state) == ("github_copilot", verifier)
    with pytest.raises(InvalidState):
        secrets.open_state(TENANT, "user-2", state)
    with pytest.raises(InvalidState):
        secrets.open_state(UUID(int=1), "user-1", state)
    with pytest.raises(InvalidState):
        secrets.open_state(TENANT, "user-1", "not-a-state")
    with pytest.raises(InvalidState):
        ConnectionSecrets("other-key").open_state(TENANT, "user-1", state)
    monkeypatch.setattr(time, "time", lambda: 10**10)
    with pytest.raises(InvalidState):
        secrets.open_state(TENANT, "user-1", state)


def test_oauth_clients_and_public_url_come_from_platform_config(tmp_path: Path) -> None:
    secret_file = tmp_path / "microsoft_client_secret"
    secret_file.write_text("file-secret\n")
    settings = load_settings(
        {
            "AGENTOS_PUBLIC_URL": "https://agents.example.com/",
            "AGENTOS_INGESTION_MICROSOFT_CLIENT_ID": "ms-client",
            "AGENTOS_INGESTION_MICROSOFT_CLIENT_SECRET_FILE": str(secret_file),
            "AGENTOS_INGESTION_GITHUB_CLIENT_ID": "",
        }
    )
    assert settings.public_url == "https://agents.example.com"
    assert settings.oauth_clients == {"copilot_studio": OAuthClient("ms-client", "file-secret")}
    assert "file-secret" not in repr(settings)
    assert load_settings({}).oauth_clients == {}
    assert load_settings({}).public_url == "http://localhost:8080"


@pytest.mark.parametrize(
    "env",
    [
        {"AGENTOS_PUBLIC_URL": "http://agents.example.com"},
        {"AGENTOS_PUBLIC_URL": "https://agents.example.com/app"},
        {"AGENTOS_PUBLIC_URL": "https://user:pw@agents.example.com"},
        {"AGENTOS_INGESTION_GITHUB_CLIENT_ID": "gh-client"},
        {"AGENTOS_INGESTION_MICROSOFT_CLIENT_SECRET_FILE": "/nonexistent/secret"},
    ],
)
def test_invalid_oauth_config_is_rejected(env: dict[str, str]) -> None:
    with pytest.raises(ConfigError):
        load_settings(env)


async def test_microsoft_sign_in_uses_pkce_discovers_environments_and_rotates() -> None:
    seen: list[tuple[str, dict[str, str]]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url).split("?")[0]
        if request.method == "POST":
            form = _form(request)
            seen.append((url, form))
            if form["grant_type"] == "authorization_code":
                return httpx.Response(
                    200,
                    json={
                        "access_token": "disco-1",
                        "refresh_token": "refresh-1",
                        "id_token": _id_token(
                            {"tid": ENTRA_TENANT, "preferred_username": "ada@contoso.com"}
                        ),
                    },
                )
            return httpx.Response(
                200, json={"access_token": "disco-2", "refresh_token": "refresh-2"}
            )
        assert request.headers["authorization"] == "Bearer disco-2"
        assert url == "https://globaldisco.crm.dynamics.com/api/discovery/v2.0/Instances"
        return httpx.Response(
            200,
            json={
                "value": [
                    {"Url": "https://sales.crm4.dynamics.com/", "FriendlyName": "Sales"},
                    {"Url": "https://evil.example.com", "FriendlyName": "Not Dataverse"},
                    {"Url": "https://contoso.crm.dynamics.com", "FriendlyName": "Contoso Default"},
                ]
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        providers = OAuthProviders(http, "https://agents.example.com", CLIENTS)
        url = urlsplit(providers.authorization_url("copilot_studio", "state-1", "verifier-1"))
        query = {k: v[0] for k, v in parse_qs(url.query).items()}
        assert (url.netloc, url.path) == (
            "login.microsoftonline.com",
            "/organizations/oauth2/v2.0/authorize",
        )
        assert query == {
            "client_id": "ms-client",
            "redirect_uri": "https://agents.example.com/ingestion/connections/callback",
            "response_type": "code",
            "response_mode": "query",
            "state": "state-1",
            "code_challenge": pkce_challenge("verifier-1"),
            "code_challenge_method": "S256",
            "scope": "https://globaldisco.crm.dynamics.com/user_impersonation offline_access "
            "openid profile",
            "prompt": "select_account",
        }

        grant = await providers.exchange("copilot_studio", "code-1", "verifier-1")
        assert (grant.credential, grant.account) == (
            {"refresh_token": "refresh-1", "tenant": ENTRA_TENANT},
            "ada@contoso.com",
        )
        scopes, rotated = await providers.scopes("copilot_studio", grant.credential)
        assert scopes == [
            Scope(
                "https://contoso.crm.dynamics.com",
                "Contoso Default",
                "https://contoso.crm.dynamics.com",
            ),
            Scope("https://sales.crm4.dynamics.com", "Sales", "https://sales.crm4.dynamics.com"),
        ]
        assert rotated == {"refresh_token": "refresh-2", "tenant": ENTRA_TENANT}

    assert seen[0] == (
        "https://login.microsoftonline.com/organizations/oauth2/v2.0/token",
        {
            "client_id": "ms-client",
            "client_secret": "ms-secret",
            "grant_type": "authorization_code",
            "code": "code-1",
            "redirect_uri": "https://agents.example.com/ingestion/connections/callback",
            "code_verifier": "verifier-1",
            "scope": "https://globaldisco.crm.dynamics.com/user_impersonation offline_access",
        },
    )
    assert seen[1][0] == f"https://login.microsoftonline.com/{ENTRA_TENANT}/oauth2/v2.0/token"
    assert seen[1][1]["refresh_token"] == "refresh-1"


async def test_microsoft_rejections_map_to_sign_in_errors() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": "invalid_grant"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        providers = OAuthProviders(http, "http://localhost:8080", CLIENTS)
        with pytest.raises(SignInRejected):
            await providers.exchange("copilot_studio", "code", "verifier")
        with pytest.raises(ReauthorizationRequired):
            await providers.access_token(
                "copilot_studio",
                {"refresh_token": "r", "tenant": ENTRA_TENANT},
                "https://contoso.crm.dynamics.com",
            )
        unconfigured = OAuthProviders(http, "http://localhost:8080", {})
        assert not unconfigured.configured("copilot_studio")
        with pytest.raises(SignInUnavailable):
            unconfigured.authorization_url("copilot_studio", "s", "v")


async def test_github_sign_in_lists_account_and_orgs_and_refreshes_expiring_tokens() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            assert request.headers["accept"] == "application/json"
            form = _form(request)
            if form["grant_type"] == "authorization_code":
                assert form["code_verifier"] == "verifier-1"
                return httpx.Response(
                    200,
                    json={
                        "access_token": "ghu_1",
                        "refresh_token": "ghr_1",
                        "expires_in": 28800,
                    },
                )
            assert form == {
                "client_id": "gh-client",
                "client_secret": "gh-secret",
                "grant_type": "refresh_token",
                "refresh_token": "ghr_1",
            }
            return httpx.Response(200, json={"access_token": "ghu_2"})
        if request.url.path == "/user":
            return httpx.Response(200, json={"login": "octo-cat"})
        assert request.url.path == "/user/orgs"
        assert request.headers["authorization"] == "Bearer ghu_2"
        return httpx.Response(
            200,
            json=[
                {"login": "zeta-labs", "description": None},
                {"login": "acme", "description": "Acme agents"},
                {"login": "bad name!"},
            ],
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        providers = OAuthProviders(http, "http://localhost:8080", CLIENTS)
        query = parse_qs(
            urlsplit(providers.authorization_url("github_copilot", "state-1", "verifier-1")).query
        )
        assert query["scope"] == ["read:org repo"]
        assert query["code_challenge_method"] == ["S256"]
        assert query["redirect_uri"] == ["http://localhost:8080/ingestion/connections/callback"]
        grant = await providers.exchange("github_copilot", "code-1", "verifier-1")
        assert grant.account == "octo-cat"
        assert grant.credential["access_token"] == "ghu_1"
        # Not yet expiring: used as is, without calling GitHub.
        assert await providers.access_token("github_copilot", grant.credential) == ("ghu_1", None)
        expiring = {**grant.credential, "expires_at": str(int(time.time()) + 60)}
        scopes, rotated = await providers.scopes("github_copilot", expiring)
        assert [(s.value, s.description) for s in scopes] == [
            ("octo-cat", "Your personal repositories"),
            ("acme", "Acme agents"),
            ("zeta-labs", None),
        ]
        assert rotated == {"access_token": "ghu_2"}


async def test_github_reports_grant_errors_in_a_200_response() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": "bad_verification_code"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        with pytest.raises(SignInRejected):
            await OAuthProviders(http, "http://localhost:8080", CLIENTS).exchange(
                "github_copilot", "code", "verifier"
            )
