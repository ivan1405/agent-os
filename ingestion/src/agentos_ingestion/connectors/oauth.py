"""Provider sign-in (OAuth 2.0 authorization code with PKCE) for cloud agent inventories.

Microsoft Entra (Copilot Studio through Dataverse) and GitHub document third-party user
authorization. OpenAI and Anthropic do not offer OAuth for their agent APIs, so they use keys.
Tokens never leave this module except sealed by the caller; nothing here logs them.
"""

import base64
import hashlib
import json
import re
import time
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode
from uuid import UUID

import httpx

from agentos_ingestion.config import OAuthClient
from agentos_ingestion.connectors.remote import DATAVERSE, GITHUB, GITHUB_NAME

type Credential = dict[str, str]

MICROSOFT_LOGIN = "https://login.microsoftonline.com"
GLOBAL_DISCOVERY = "https://globaldisco.crm.dynamics.com"
GITHUB_LOGIN = "https://github.com/login/oauth"
CALLBACK_PATH = "/ingestion/connections/callback"
SIGN_IN_KINDS = ("copilot_studio", "github_copilot")
MAX_SCOPES = 200


class ReauthorizationRequired(Exception):
    """The provider rejected the stored grant; the user has to sign in again."""


class SignInUnavailable(Exception):
    """The platform administrator has not configured sign-in for this provider."""


class SignInRejected(Exception):
    """The provider refused the authorization code (expired, reused or for another app)."""


@dataclass(frozen=True, slots=True)
class Grant:
    credential: Credential
    account: str | None


@dataclass(frozen=True, slots=True)
class Scope:
    value: str
    label: str
    description: str | None = None


def pkce_challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode("ascii")


def _id_token_claims(token: object) -> dict[str, Any]:
    # Received directly from the token endpoint over TLS, so the issuer is already
    # authenticated (OpenID Connect Core 3.1.3.7); only display claims and the tenant are read.
    if not isinstance(token, str) or token.count(".") != 2:
        return {}
    payload = token.split(".")[1]
    try:
        claims = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    except ValueError:
        return {}
    return claims if isinstance(claims, dict) else {}


def _text(value: object, limit: int = 120) -> str | None:
    return (value.strip()[:limit] or None) if isinstance(value, str) else None


class OAuthProviders:
    def __init__(
        self, http: httpx.AsyncClient, public_url: str, clients: Mapping[str, OAuthClient]
    ) -> None:
        self.http = http
        self.redirect_uri = public_url.rstrip("/") + CALLBACK_PATH
        self.clients = {kind: client for kind, client in clients.items() if kind in SIGN_IN_KINDS}

    def configured(self, kind: str) -> bool:
        return kind in self.clients

    def _client(self, kind: str) -> OAuthClient:
        client = self.clients.get(kind)
        if client is None:
            raise SignInUnavailable(kind)
        return client

    def authorization_url(self, kind: str, state: str, verifier: str) -> str:
        client = self._client(kind)
        common = {
            "client_id": client.client_id,
            "redirect_uri": self.redirect_uri,
            "response_type": "code",
            "state": state,
            "code_challenge": pkce_challenge(verifier),
            "code_challenge_method": "S256",
        }
        if kind == "copilot_studio":
            query = {
                **common,
                "response_mode": "query",
                "scope": f"{GLOBAL_DISCOVERY}/user_impersonation offline_access openid profile",
                "prompt": "select_account",
            }
            return f"{MICROSOFT_LOGIN}/organizations/oauth2/v2.0/authorize?{urlencode(query)}"
        # `scope` applies to OAuth apps; GitHub Apps use their configured permissions instead.
        query = {**common, "scope": "read:org repo", "allow_signup": "false"}
        return f"{GITHUB_LOGIN}/authorize?{urlencode(query)}"

    async def exchange(self, kind: str, code: str, verifier: str) -> Grant:
        client = self._client(kind)
        form = {
            "client_id": client.client_id,
            "client_secret": client.client_secret,
            "grant_type": "authorization_code",
            "code": code,
            "redirect_uri": self.redirect_uri,
            "code_verifier": verifier,
        }
        if kind == "copilot_studio":
            response = await self.http.post(
                f"{MICROSOFT_LOGIN}/organizations/oauth2/v2.0/token",
                data={**form, "scope": f"{GLOBAL_DISCOVERY}/user_impersonation offline_access"},
            )
            if response.status_code == 400:
                raise SignInRejected
            response.raise_for_status()
            body = response.json()
            claims = _id_token_claims(body.get("id_token"))
            tenant = str(UUID(str(claims.get("tid"))))
            refresh = body["refresh_token"]
            if not isinstance(refresh, str) or not refresh:
                raise ValueError("Missing refresh token")
            account = _text(claims.get("preferred_username")) or _text(claims.get("name"))
            return Grant({"refresh_token": refresh, "tenant": tenant}, account)
        tokens = await self._github_token(form, SignInRejected)
        user = await self._github_json(tokens["access_token"], "/user")
        return Grant(tokens, _text(user.get("login")) if isinstance(user, dict) else None)

    async def access_token(
        self, kind: str, credential: Credential, resource: str | None = None
    ) -> tuple[str, Credential | None]:
        """A usable access token and, when the provider rotated it, the credential to store."""
        client = self._client(kind)
        if kind == "copilot_studio":
            if resource is None:
                raise ValueError("Missing resource")
            tenant = str(UUID(credential["tenant"]))
            response = await self.http.post(
                f"{MICROSOFT_LOGIN}/{tenant}/oauth2/v2.0/token",
                data={
                    "client_id": client.client_id,
                    "client_secret": client.client_secret,
                    "grant_type": "refresh_token",
                    "refresh_token": credential["refresh_token"],
                    "scope": f"{resource}/user_impersonation offline_access",
                },
            )
            if response.status_code in (400, 401):
                raise ReauthorizationRequired
            response.raise_for_status()
            body = response.json()
            rotated = body.get("refresh_token")
            updated = (
                {**credential, "refresh_token": rotated}
                if isinstance(rotated, str) and rotated and rotated != credential["refresh_token"]
                else None
            )
            return str(body["access_token"]), updated
        expires = credential.get("expires_at")
        refresh = credential.get("refresh_token")
        if not refresh or not expires or int(expires) > time.time() + 300:
            return credential["access_token"], None
        tokens = await self._github_token(
            {
                "client_id": client.client_id,
                "client_secret": client.client_secret,
                "grant_type": "refresh_token",
                "refresh_token": refresh,
            },
            ReauthorizationRequired,
        )
        return tokens["access_token"], tokens

    async def scopes(
        self, kind: str, credential: Credential
    ) -> tuple[list[Scope], Credential | None]:
        """What the signed-in account can sync: Dataverse environments or GitHub organizations."""
        if kind == "copilot_studio":
            token, rotated = await self.access_token(kind, credential, GLOBAL_DISCOVERY)
            response = await self.http.get(
                f"{GLOBAL_DISCOVERY}/api/discovery/v2.0/Instances",
                params={"$select": "Url,FriendlyName,UniqueName"},
                headers={"Authorization": f"Bearer {token}"},
            )
            if response.status_code in (401, 403):
                raise ReauthorizationRequired
            response.raise_for_status()
            found: dict[str, Scope] = {}
            for item in response.json()["value"][:MAX_SCOPES]:
                url = str(item.get("Url") or "").lower().rstrip("/")
                if DATAVERSE.fullmatch(url):
                    label = _text(item.get("FriendlyName")) or _text(item.get("UniqueName"))
                    found[url] = Scope(url, label or url.removeprefix("https://"), url)
            return sorted(found.values(), key=lambda s: s.label.lower()), rotated
        token, rotated = await self.access_token(kind, credential)
        user = await self._github_json(token, "/user")
        organizations = await self._github_json(
            token, "/user/orgs", params={"per_page": MAX_SCOPES // 2}
        )
        scopes = sorted(
            (
                Scope(item["login"], item["login"], _text(item.get("description"), 200))
                for item in organizations
                if isinstance(item, dict)
                and isinstance(item.get("login"), str)
                and re.fullmatch(GITHUB_NAME, item["login"])
            ),
            key=lambda s: s.label.lower(),
        )
        login = user.get("login") if isinstance(user, dict) else None
        if isinstance(login, str) and re.fullmatch(GITHUB_NAME, login):
            scopes.insert(0, Scope(login, login, "Your personal repositories"))
        return scopes, rotated

    async def _github_token(self, form: dict[str, str], rejected: type[Exception]) -> Credential:
        response = await self.http.post(
            f"{GITHUB_LOGIN}/access_token", data=form, headers={"Accept": "application/json"}
        )
        response.raise_for_status()
        body = response.json()
        # GitHub reports grant errors with HTTP 200 and an `error` field.
        if body.get("error") or not isinstance(body.get("access_token"), str):
            raise rejected
        tokens = {"access_token": body["access_token"]}
        if isinstance(body.get("refresh_token"), str) and isinstance(body.get("expires_in"), int):
            tokens["refresh_token"] = body["refresh_token"]
            tokens["expires_at"] = str(int(time.time()) + body["expires_in"])
        return tokens

    async def _github_json(
        self, token: str, path: str, params: dict[str, str | int] | None = None
    ) -> Any:
        response = await self.http.get(
            f"{GITHUB}{path}",
            params=params,
            headers={"Authorization": f"Bearer {token}", "Accept": "application/vnd.github+json"},
        )
        if response.status_code in (401, 403):
            raise ReauthorizationRequired
        response.raise_for_status()
        return response.json()
