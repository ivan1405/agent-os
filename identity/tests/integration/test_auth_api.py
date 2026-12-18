from uuid import UUID

import httpx
import pytest
from agentos_auth import Principal, ServiceTokenProvider, TokenVerifier

pytestmark = pytest.mark.integration

PASSWORD = "agentos-dev"
NORTHWIND = "0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01"
CONTOSO = "6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02"
GRACE = "a1000000-0000-4000-8000-000000000002"


async def login(client: httpx.AsyncClient, email: str, **extra: str) -> httpx.Response:
    return await client.post(
        "/api/v1/auth/login", json={"email": email, "password": PASSWORD, **extra}
    )


def bearer(response: httpx.Response) -> dict[str, str]:
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


def cookie(response: httpx.Response, name: str) -> str:
    value = response.cookies.get(name)
    assert value, f"{name} cookie missing"
    return value


async def refresh(client: httpx.AsyncClient, refresh_token: str) -> httpx.Response:
    client.cookies.clear()
    return await client.post(
        "/api/v1/auth/refresh", headers={"Cookie": f"agentos_rt={refresh_token}"}
    )


def verifier(client: httpx.AsyncClient) -> TokenVerifier:
    return TokenVerifier("http://testserver/internal/v1/jwks", client)


async def test_login_sets_cookies_and_returns_a_verifiable_token(
    client: httpx.AsyncClient,
) -> None:
    response = await login(client, "Ada@Northwind.example ")

    assert response.status_code == 200
    body = response.json()
    assert body["token_type"] == "Bearer"
    assert body["expires_in"] == 900
    assert body["user"] == {
        "id": "a1000000-0000-4000-8000-000000000001",
        "email": "ada@northwind.example",
        "name": "Ada Lovelace",
        "platform_operator": False,
    }
    assert body["tenant"] == {
        "id": NORTHWIND,
        "slug": "northwind",
        "name": "Northwind Labs",
        "role": "admin",
    }
    assert "refresh_token" not in body
    set_cookies = response.headers.get_list("set-cookie")
    access = next(item for item in set_cookies if item.startswith("agentos_at="))
    refresh_cookie = next(item for item in set_cookies if item.startswith("agentos_rt="))
    assert "HttpOnly" in access and "Path=/" in access and "Max-Age=900" in access
    assert "HttpOnly" in refresh_cookie and "Path=/api/v1/auth" in refresh_cookie
    assert "SameSite=strict" in refresh_cookie
    assert response.headers["cache-control"] == "no-store"

    principal = await verifier(client).verify(body["access_token"])
    assert principal.subject == "a1000000-0000-4000-8000-000000000001"
    assert (principal.tenant_id, principal.role) == (UUID(NORTHWIND), "admin")


@pytest.mark.parametrize(
    ("email", "password"),
    [("ada@northwind.example", "wrong-password"), ("nobody@northwind.example", PASSWORD)],
)
async def test_bad_credentials_are_indistinguishable(
    client: httpx.AsyncClient, email: str, password: str
) -> None:
    response = await client.post("/api/v1/auth/login", json={"email": email, "password": password})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"
    assert response.json()["error"]["message"] == "The email or password is incorrect."


async def test_repeated_failures_are_rate_limited(client: httpx.AsyncClient) -> None:
    for _ in range(5):
        failed = await client.post(
            "/api/v1/auth/login", json={"email": "alan@northwind.example", "password": "nope"}
        )
        assert failed.status_code == 401
    blocked = await login(client, "alan@northwind.example")
    assert blocked.status_code == 429
    assert blocked.json()["error"]["code"] == "rate_limited"
    assert int(blocked.headers["retry-after"]) > 0


async def test_login_into_a_foreign_tenant_is_not_found(client: httpx.AsyncClient) -> None:
    response = await login(client, "grace@northwind.example", tenant_id=CONTOSO)
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "not_found"


async def test_me_ignores_spoofed_identity_headers(client: httpx.AsyncClient) -> None:
    session = await login(client, "grace@northwind.example")
    client.cookies.clear()
    spoofed = {
        **bearer(session),
        "X-Tenant-Id": CONTOSO,
        "X-Role": "admin",
        "X-User-Id": "b2000000-0000-4000-8000-000000000001",
    }

    me = await client.get("/api/v1/me", headers=spoofed)
    members = await client.get("/api/v1/identity/members", headers=spoofed)

    assert me.status_code == 200
    assert me.json()["tenant"] == {
        "id": NORTHWIND,
        "slug": "northwind",
        "name": "Northwind Labs",
        "role": "builder",
    }
    assert me.json()["user"]["email"] == "grace@northwind.example"
    assert members.status_code == 403


async def test_switch_tenant_for_a_user_in_two_tenants(client: httpx.AsyncClient) -> None:
    session = await login(client, "linus@both.example")
    assert session.json()["tenant"]["slug"] == "contoso"
    assert session.json()["tenant"]["role"] == "viewer"

    switched = await client.post(
        "/api/v1/auth/switch-tenant", json={"tenant_id": NORTHWIND}, headers=bearer(session)
    )
    assert switched.status_code == 200
    assert switched.json()["tenant"]["role"] == "builder"
    assert "agentos_rt" not in switched.cookies
    principal = await verifier(client).verify(switched.json()["access_token"])
    assert (principal.tenant_id, principal.role) == (UUID(NORTHWIND), "builder")

    me = await client.get("/api/v1/me", headers=bearer(switched))
    assert [item["slug"] for item in me.json()["memberships"]] == ["contoso", "northwind"]
    assert me.json()["tenant"]["slug"] == "northwind"

    elsewhere = await client.post(
        "/api/v1/auth/switch-tenant",
        json={"tenant_id": "00000000-0000-4000-8000-000000000000"},
        headers=bearer(switched),
    )
    assert elsewhere.status_code == 404

    rotated = await refresh(client, cookie(session, "agentos_rt"))
    assert rotated.json()["tenant"]["slug"] == "northwind"


async def test_refresh_rotates_the_token(client: httpx.AsyncClient) -> None:
    session = await login(client, "omar@contoso.example")
    first = cookie(session, "agentos_rt")

    rotated = await refresh(client, first)
    assert rotated.status_code == 200
    second = cookie(rotated, "agentos_rt")
    assert second != first
    assert rotated.json()["tenant"]["slug"] == "contoso"
    assert (await client.get("/api/v1/me", headers=bearer(rotated))).status_code == 200

    again = await refresh(client, second)
    assert again.status_code == 200


async def test_refresh_reuse_revokes_the_session_family(client: httpx.AsyncClient) -> None:
    session = await login(client, "maya@contoso.example")
    stolen = cookie(session, "agentos_rt")
    legitimate = await refresh(client, stolen)
    current_refresh = cookie(legitimate, "agentos_rt")

    replay = await refresh(client, stolen)

    assert replay.status_code == 401
    assert replay.json()["error"]["code"] == "unauthenticated"
    cleared = replay.headers.get_list("set-cookie")
    assert any(item.startswith('agentos_rt=""') and "Max-Age=0" in item for item in cleared)
    assert (await refresh(client, current_refresh)).status_code == 401
    client.cookies.clear()
    me = await client.get("/api/v1/me", headers=bearer(legitimate))
    assert me.status_code == 401
    other = await login(client, "maya@contoso.example")
    assert (await client.get("/api/v1/me", headers=bearer(other))).status_code == 200


async def test_logout_revokes_the_session(client: httpx.AsyncClient) -> None:
    session = await login(client, "grace@northwind.example")
    refresh_token = cookie(session, "agentos_rt")

    client.cookies.clear()
    out = await client.post(
        "/api/v1/auth/logout",
        headers={**bearer(session), "Cookie": f"agentos_rt={refresh_token}"},
    )

    assert out.status_code == 204
    assert (await refresh(client, refresh_token)).status_code == 401
    client.cookies.clear()
    assert (await client.get("/api/v1/me", headers=bearer(session))).status_code == 401


async def test_logout_with_access_token_only(client: httpx.AsyncClient) -> None:
    session = await login(client, "alan@northwind.example")
    client.cookies.clear()
    out = await client.post("/api/v1/auth/logout", headers=bearer(session))
    assert out.status_code == 204
    assert (await client.get("/api/v1/me", headers=bearer(session))).status_code == 401


async def test_refresh_without_cookie_is_unauthenticated(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/v1/auth/refresh")
    assert response.status_code == 401
    assert (await refresh(client, "not-a-real-token")).status_code == 401


async def test_operator_has_no_tenant(client: httpx.AsyncClient) -> None:
    session = await login(client, "operator@agentos.example")
    assert session.json()["tenant"] is None
    assert session.json()["user"]["platform_operator"] is True
    client.cookies.clear()
    me = await client.get("/api/v1/me", headers=bearer(session))
    assert me.json()["memberships"] == []
    assert me.json()["tenant"] is None


async def test_service_tokens_for_provisioned_modules(client: httpx.AsyncClient) -> None:
    provider = ServiceTokenProvider(
        "http://testserver", "licensing", "licensing-test-secret", client
    )
    token = await provider.token()
    principal = await verifier(client).verify(token)
    assert principal == Principal(subject="service:licensing", kind="service")

    wrong = await client.post(
        "/internal/v1/service-tokens", json={"service_id": "licensing", "secret": "guess"}
    )
    assert wrong.status_code == 401
    unknown = await client.post(
        "/internal/v1/service-tokens",
        json={"service_id": "registry", "secret": "licensing-test-secret"},
    )
    assert unknown.status_code == 401

    as_user = await client.get("/api/v1/me", headers={"Authorization": f"Bearer {token}"})
    assert as_user.status_code == 403


async def test_jwks_and_readiness(client: httpx.AsyncClient) -> None:
    keys = (await client.get("/internal/v1/jwks")).json()["keys"]
    assert len(keys) == 1
    assert {key: keys[0][key] for key in ("kty", "crv", "alg", "use")} == {
        "kty": "OKP",
        "crv": "Ed25519",
        "alg": "EdDSA",
        "use": "sig",
    }
    assert "d" not in keys[0]
    ready = await client.get("/health/ready")
    assert ready.status_code == 200
    assert ready.json() == {"status": "ready", "checks": {"database": "ok"}}
    assert (await client.get("/health/live")).json() == {"status": "ok"}
