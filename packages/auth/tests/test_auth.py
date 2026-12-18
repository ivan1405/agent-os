import time
from collections.abc import Callable
from typing import Any
from uuid import UUID

import httpx
import pytest
from agentos_service_kit import install_error_handlers
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from fastapi import Depends, FastAPI

from agentos_auth import (
    Auth,
    EntitlementClient,
    InvalidTokenError,
    ModuleManifest,
    Principal,
    ServiceTokenProvider,
    TokenVerifier,
)

NORTHWIND = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
MANIFEST = {
    "id": "finops",
    "kind": "optional",
    "entitlement": "finops",
    "actions": [
        {"id": "finops.cost.read", "min_role": "viewer", "licensed": True},
        {"id": "finops.budget.write", "min_role": "admin", "licensed": True},
        {"id": "finops.rates.read", "min_role": "viewer"},
        {"id": "finops.grants.manage", "min_role": "operator"},
    ],
}


class JwksServer:
    def __init__(self, jwks: dict[str, Any]) -> None:
        self.jwks = jwks
        self.calls = 0

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.url == "http://identity:8000/internal/v1/jwks"
        self.calls += 1
        return httpx.Response(200, json=self.jwks)


def verifier_for(server: JwksServer) -> TokenVerifier:
    http = httpx.AsyncClient(transport=httpx.MockTransport(server.handler))
    return TokenVerifier("http://identity:8000/internal/v1/jwks", http, min_refresh_seconds=0)


async def test_access_token_becomes_tenant_scoped_principal(
    jwks: dict[str, Any], mint: Callable[..., str]
) -> None:
    principal = await verifier_for(JwksServer(jwks)).verify(mint())
    assert principal.kind == "user"
    assert principal.tenant_id == NORTHWIND
    assert principal.role == "builder"
    assert principal.user_id == UUID("a1000000-0000-4000-8000-000000000002")
    assert principal.satisfies("builder")
    assert not principal.satisfies("admin")
    assert not principal.satisfies("operator")


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"exp": int(time.time()) - 60}, "expired"),
        ({"aud": "someone-else"}, "wrong audience"),
        ({"iss": "attacker"}, "wrong issuer"),
        ({"typ": "refresh"}, "unknown token type"),
        ({"role": "owner"}, "unknown role"),
        ({"tid": None}, "role without tenant"),
        ({"jti": ...}, "missing jti"),
        ({"typ": "service", "sub": "registry"}, "service subject without prefix"),
    ],
)
async def test_rejects_invalid_claims(
    jwks: dict[str, Any], mint: Callable[..., str], overrides: dict[str, Any], reason: str
) -> None:
    with pytest.raises(InvalidTokenError):
        await verifier_for(JwksServer(jwks)).verify(mint(**overrides))


async def test_rejects_token_signed_by_another_key(
    jwks: dict[str, Any], mint: Callable[..., str]
) -> None:
    forged = mint(key=Ed25519PrivateKey.generate())
    with pytest.raises(InvalidTokenError):
        await verifier_for(JwksServer(jwks)).verify(forged)


async def test_rejects_hs256_token_even_with_known_kid(jwks: dict[str, Any]) -> None:
    import jwt as pyjwt

    forged = pyjwt.encode({"sub": "x"}, "secret", algorithm="HS256", headers={"kid": "test-key-1"})
    with pytest.raises(InvalidTokenError, match="unsupported"):
        await verifier_for(JwksServer(jwks)).verify(forged)


async def test_unknown_kid_refreshes_keys_once_then_caches(
    jwks: dict[str, Any], mint: Callable[..., str]
) -> None:
    server = JwksServer({"keys": []})
    verifier = verifier_for(server)
    with pytest.raises(InvalidTokenError, match="unknown signing key"):
        await verifier.verify(mint())
    server.jwks = jwks
    await verifier.verify(mint())
    await verifier.verify(mint())
    assert server.calls == 2


async def test_service_token_principal(jwks: dict[str, Any], mint: Callable[..., str]) -> None:
    token = mint(typ="service", sub="service:runtime", tid=..., role=..., sid=..., op=...)
    principal = await verifier_for(JwksServer(jwks)).verify(token)
    assert principal.kind == "service"
    assert principal.service_id == "runtime"
    assert not principal.satisfies("viewer")


class FakeLicensing:
    """Identity and licensing doubles that assert the exact calls a service makes."""

    def __init__(self, status: str | None, fail: bool = False) -> None:
        self.status = status
        self.fail = fail
        self.entitlement_calls: list[str] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path == "/internal/v1/service-tokens":
            assert request.read() == b'{"service_id":"finops","secret":"finops-secret"}'
            return httpx.Response(200, json={"access_token": "svc-token", "expires_in": 300})
        assert request.headers["authorization"] == "Bearer svc-token"
        self.entitlement_calls.append(request.url.path)
        if self.fail:
            return httpx.Response(500)
        return httpx.Response(200, json={"status": self.status})


def build_app(jwks: dict[str, Any], licensing: FakeLicensing) -> FastAPI:
    http = httpx.AsyncClient(transport=httpx.MockTransport(licensing.handler))
    tokens = ServiceTokenProvider("http://identity:8000", "finops", "finops-secret", http)
    auth = Auth(
        verifier_for(JwksServer(jwks)),
        ModuleManifest.from_dict(MANIFEST),
        EntitlementClient("http://licensing:8000", tokens, http),
    )
    app = FastAPI()
    install_error_handlers(app)

    @app.get("/costs")
    async def costs(p: Principal = Depends(auth.require("finops.cost.read"))) -> dict[str, str]:
        return {"tenant": str(p.tenant_id)}

    @app.put("/budgets")
    async def budgets(p: Principal = Depends(auth.require("finops.budget.write"))) -> None:
        return None

    @app.get("/rates")
    async def rates(p: Principal = Depends(auth.require("finops.rates.read"))) -> None:
        return None

    @app.post("/internal/backfill")
    async def backfill(p: Principal = Depends(auth.require_service({"licensing"}))) -> None:
        return None

    return app


def client(app: FastAPI) -> httpx.AsyncClient:
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://finops")


async def test_licensed_action_checks_active_grant_for_token_tenant(
    jwks: dict[str, Any], mint: Callable[..., str]
) -> None:
    licensing = FakeLicensing("active")
    async with client(build_app(jwks, licensing)) as c:
        response = await c.get("/costs", cookies={"agentos_at": mint(role="viewer")})
    assert response.status_code == 200
    assert response.json() == {"tenant": str(NORTHWIND)}
    assert licensing.entitlement_calls == [f"/internal/v1/entitlements/{NORTHWIND}/finops"]


@pytest.mark.parametrize("status", ["none", "revoked", "expired", "suspended"])
async def test_inactive_grant_denies_with_module_not_licensed(
    jwks: dict[str, Any], mint: Callable[..., str], status: str
) -> None:
    async with client(build_app(jwks, FakeLicensing(status))) as c:
        response = await c.get("/costs", headers={"Authorization": f"Bearer {mint()}"})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "module_not_licensed"


async def test_licensing_failure_fails_closed(
    jwks: dict[str, Any], mint: Callable[..., str]
) -> None:
    async with client(build_app(jwks, FakeLicensing(None, fail=True))) as c:
        response = await c.get("/costs", headers={"Authorization": f"Bearer {mint()}"})
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "dependency_unavailable"


async def test_role_is_checked_before_licensing(
    jwks: dict[str, Any], mint: Callable[..., str]
) -> None:
    licensing = FakeLicensing("active")
    async with client(build_app(jwks, licensing)) as c:
        response = await c.put("/budgets", cookies={"agentos_at": mint(role="builder")})
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"
    assert licensing.entitlement_calls == []


async def test_unlicensed_action_skips_licensing(
    jwks: dict[str, Any], mint: Callable[..., str]
) -> None:
    licensing = FakeLicensing("none")
    async with client(build_app(jwks, licensing)) as c:
        response = await c.get("/rates", cookies={"agentos_at": mint(role="viewer")})
    assert response.status_code == 200
    assert licensing.entitlement_calls == []


async def test_missing_token_is_unauthenticated(jwks: dict[str, Any]) -> None:
    async with client(build_app(jwks, FakeLicensing("active"))) as c:
        response = await c.get("/costs")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


async def test_internal_route_accepts_only_listed_services(
    jwks: dict[str, Any], mint: Callable[..., str]
) -> None:
    service = {"tid": ..., "role": ..., "sid": ..., "op": ..., "typ": "service"}
    async with client(build_app(jwks, FakeLicensing("active"))) as c:
        allowed = await c.post(
            "/internal/backfill",
            headers={"Authorization": f"Bearer {mint(sub='service:licensing', **service)}"},
        )
        other_service = await c.post(
            "/internal/backfill",
            headers={"Authorization": f"Bearer {mint(sub='service:runtime', **service)}"},
        )
        user = await c.post("/internal/backfill", cookies={"agentos_at": mint(role="admin")})
    assert allowed.status_code == 200
    assert other_service.status_code == 403
    assert user.status_code == 403


def test_manifest_rejects_licensed_actions_without_entitlement() -> None:
    with pytest.raises(ValueError, match="no entitlement"):
        ModuleManifest.from_dict({**MANIFEST, "entitlement": None})


def test_unknown_action_fails_at_route_definition(jwks: dict[str, Any]) -> None:
    auth = Auth(verifier_for(JwksServer(jwks)), ModuleManifest.from_dict(MANIFEST))
    with pytest.raises(KeyError, match=r"finops\.missing"):
        auth.require("finops.missing")
