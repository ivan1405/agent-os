import asyncio
import time

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tests.conftest import CONTOSO, GRACE, KID, MAYA, NORTHWIND, Mint
from tests.integration.conftest import FRONTEND_PAGE, Stack

pytestmark = pytest.mark.integration
SECURITY_HEADERS = ("x-content-type-options", "x-frame-options", "content-security-policy")


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def code(response: httpx.Response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


async def raw_get(port: int, target: str) -> int:
    """Sends the request line verbatim; httpx would normalise dot segments client-side."""
    reader, writer = await asyncio.open_connection("127.0.0.1", port)
    writer.write(
        f"GET {target} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n".encode()
    )
    await writer.drain()
    data = await reader.read()
    writer.close()
    return int(data.split(b" ", 2)[1])


async def test_prefixes_are_forwarded_unchanged_without_spoofable_headers(
    client: httpx.AsyncClient, mint: Mint
) -> None:
    response = await client.get(
        "/api/v1/registry/agents/7?view=full&cursor=a%2Bb",
        headers={
            **bearer(mint()),
            "X-Tenant-Id": CONTOSO,
            "X-Role": "admin",
            "X-User-Id": MAYA,
            "X-Principal": "service:registry",
            "X-Entitlement-Finops": "active",
            "X-Forwarded-For": "203.0.113.9",
            "X-Correlation-Id": "corr-gw-1",
        },
    )

    body = response.json()
    assert (response.status_code, body["module"], body["path"], body["query"]) == (
        200,
        "registry",
        "/api/v1/registry/agents/7",
        "view=full&cursor=a%2Bb",
    )
    assert sorted(name for name in body["headers"] if name.startswith("x-")) == ["x-correlation-id"]
    assert body["headers"]["x-correlation-id"] == "corr-gw-1"
    assert body["headers"]["authorization"].startswith("Bearer ey")
    assert response.headers["x-correlation-id"] == "corr-gw-1"
    assert {name: response.headers[name] for name in (*SECURITY_HEADERS, "cache-control")} == {
        "x-content-type-options": "nosniff",
        "x-frame-options": "DENY",
        "content-security-policy": "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
        "cache-control": "no-store",
    }


async def test_a_correlation_id_is_generated_and_propagated(
    client: httpx.AsyncClient, mint: Mint
) -> None:
    response = await client.get("/api/v1/registry/agents", headers=bearer(mint()))
    generated = response.headers["x-correlation-id"]
    assert len(generated) == 32 and int(generated, 16) >= 0
    assert response.json()["headers"]["x-correlation-id"] == generated


async def test_non_public_routes_need_a_valid_identity_token(
    client: httpx.AsyncClient, mint: Mint
) -> None:
    forged = jwt.encode(
        {"sub": GRACE}, Ed25519PrivateKey.generate(), algorithm="EdDSA", headers={"kid": KID}
    )
    expired = mint(iat=int(time.time()) - 7200, exp=int(time.time()) - 3600)
    responses = [
        await client.get("/api/v1/registry/agents"),
        await client.get("/api/v1/registry/agents", headers=bearer(forged)),
        await client.get("/api/v1/registry/agents", headers=bearer(expired)),
    ]
    public = await client.post("/api/v1/auth/login", json={"email": "grace@northwind.example"})

    assert [code(r) for r in responses] == [(401, "unauthenticated")] * 3
    assert (public.status_code, public.json()["module"], public.json()["path"]) == (
        200,
        "identity",
        "/api/v1/auth/login",
    )


async def test_internal_routes_and_path_tricks_never_reach_a_module(stack: Stack) -> None:
    port = stack.ports["gateway"]
    targets = [
        "/internal/v1/jwks",
        "/internal/v1/service-tokens",
        "/api/v1/registry/../../internal/v1/jwks",
        "/api/v1/registry/%2e%2e/%2e%2e/internal/v1/jwks",
        "/api/v1/registry/agents%2F..%2F..%2Finternal",
    ]
    assert [await raw_get(port, target) for target in targets] == [404, 404, 400, 400, 400]


async def test_server_sent_events_stream_before_the_module_finishes(
    client: httpx.AsyncClient, stack: Stack, mint: Mint
) -> None:
    headers = {**bearer(mint()), "Accept": "text/event-stream"}
    async with client.stream("GET", "/api/v1/registry/stream", headers=headers) as response:
        assert response.headers["content-type"].startswith("text/event-stream")
        chunks = response.aiter_raw()
        first = b""
        while b"\n\n" not in first:
            first += await asyncio.wait_for(anext(chunks), 5)
        stack.release.set()
        rest = b"".join([chunk async for chunk in chunks])

    assert (first, rest) == (b"data: one\n\n", b"data: two\n\n")


async def test_request_bodies_over_the_limit_are_rejected(
    client: httpx.AsyncClient, mint: Mint
) -> None:
    async def chunked() -> object:
        for _ in range(2):
            yield b"x" * 600

    small = await client.post("/api/v1/registry/echo", content=b"x" * 1000, headers=bearer(mint()))
    large = await client.post("/api/v1/registry/echo", content=b"x" * 2048, headers=bearer(mint()))
    streamed = await client.post("/api/v1/registry/echo", content=chunked(), headers=bearer(mint()))  # type: ignore[arg-type]

    assert (small.status_code, small.json()["body_bytes"]) == (200, 1000)
    assert [code(large), code(streamed)] == [(413, "bad_request")] * 2


async def test_cookie_authenticated_unsafe_requests_need_this_origin(
    client: httpx.AsyncClient, stack: Stack, mint: Mint
) -> None:
    cookie = {"Cookie": f"agentos_at={mint()}"}
    no_origin = await client.post("/api/v1/registry/agents", json={}, headers=cookie)
    same_origin = await client.post(
        "/api/v1/registry/agents", json={}, headers={**cookie, "Origin": stack.url}
    )
    cross_site = await client.post(
        "/api/v1/registry/agents", json={}, headers={**cookie, "Origin": "https://evil.example"}
    )

    assert [no_origin.status_code, same_origin.status_code, cross_site.status_code] == [
        403,
        200,
        403,
    ]
    assert same_origin.json()["method"] == "POST"


async def test_a_module_that_starts_late_becomes_reachable(
    client: httpx.AsyncClient, stack: Stack, mint: Mint
) -> None:
    stack.licensing.grants[(NORTHWIND, "finops")] = "active"
    headers = bearer(mint())

    before = await client.get("/api/v1/finops/costs", headers=headers)
    capabilities_before = await client.get("/api/v1/me/capabilities", headers=headers)
    await stack.start("finops")
    after = await client.get("/api/v1/finops/costs", headers=headers)
    capabilities_after = await client.get("/api/v1/me/capabilities", headers=headers)

    def finops(response: httpx.Response) -> dict[str, object]:
        return next(m for m in response.json()["modules"] if m["id"] == "finops")

    assert code(before) == (503, "module_unavailable")
    assert (after.status_code, after.json()["module"]) == (200, "finops")
    assert finops(capabilities_before) == {
        "id": "finops",
        "kind": "optional",
        "available": False,
        "licensed": True,
        "actions": [],
        "reason": "unavailable",
    }
    assert finops(capabilities_after) == {
        "id": "finops",
        "kind": "optional",
        "available": True,
        "licensed": True,
        "actions": ["finops.costs.read"],
        "reason": "available",
    }


async def test_licensed_modules_follow_the_grant_and_fail_closed(
    client: httpx.AsyncClient, stack: Stack, mint: Mint
) -> None:
    await stack.start("finops")
    grace = bearer(mint())
    maya = {**bearer(mint(sub=MAYA, tid=CONTOSO, role="admin")), "X-Tenant-Id": NORTHWIND}

    async def finops_status(headers: dict[str, str]) -> int:
        return (await client.get("/api/v1/finops/costs", headers=headers)).status_code

    observed = []
    for status in ("active", "suspended", "revoked", "expired", "active"):
        stack.licensing.grants[(NORTHWIND, "finops")] = status
        observed.append((status, await finops_status(grace), await finops_status(maya)))
    denied = await client.get("/api/v1/finops/costs", headers=maya)

    await stack.stop("licensing")
    outage = await client.get("/api/v1/finops/costs", headers=grace)
    core_during_outage = await client.get("/api/v1/registry/agents", headers=grace)
    capabilities = await client.get("/api/v1/me/capabilities", headers=grace)
    await stack.start("licensing")
    recovered = await client.get("/api/v1/finops/costs", headers=grace)

    assert observed == [
        ("active", 200, 403),
        ("suspended", 403, 403),
        ("revoked", 403, 403),
        ("expired", 403, 403),
        ("active", 200, 403),
    ]
    assert code(denied) == (403, "module_not_licensed")
    assert code(outage) == (503, "dependency_unavailable")
    assert core_during_outage.status_code == 200
    assert capabilities.json()["partial"] is True
    assert recovered.status_code == 200
    assert set(stack.licensing.callers) == {"service:api-gateway"}


async def test_capabilities_for_the_signed_in_user(
    client: httpx.AsyncClient, stack: Stack, mint: Mint
) -> None:
    stack.licensing.grants[(NORTHWIND, "finops")] = "active"

    response = await client.get("/api/v1/me/capabilities", headers=bearer(mint()))
    anonymous = await client.get("/api/v1/me/capabilities")
    service = await client.get("/api/v1/me/capabilities", headers=bearer(mint(service="registry")))

    body = response.json()
    assert (body["tenant_id"], body["principal"], body["partial"]) == (
        NORTHWIND,
        {"user_id": GRACE, "role": "builder", "platform_operator": False},
        False,
    )
    assert [
        (m["id"], m["available"], m["licensed"], m["actions"], m["reason"]) for m in body["modules"]
    ] == [
        ("api-gateway", True, True, [], "available"),
        ("finops", False, True, [], "unavailable"),
        ("identity", True, True, [], "forbidden"),
        ("licensing", True, True, [], "forbidden"),
        ("registry", True, True, ["registry.agent.read", "registry.agent.write"], "available"),
    ]
    assert [code(anonymous), code(service)] == [(401, "unauthenticated"), (403, "forbidden")]


async def test_mcp_frontend_and_unknown_paths(client: httpx.AsyncClient, mint: Mint) -> None:
    mcp = await client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": "initialize"})
    page = await client.get("/registry/agents")
    unknown = await client.get("/api/v1/unknown", headers=bearer(mint()))
    wrong_method = await client.post("/api/v1/me/capabilities", headers=bearer(mint()))

    assert (mcp.status_code, mcp.json()["module"], mcp.json()["path"]) == (
        200,
        "distribution",
        "/mcp",
    )
    assert (page.status_code, page.text) == (200, FRONTEND_PAGE)
    assert page.headers["content-security-policy"].startswith("default-src 'self'")
    assert page.headers["x-frame-options"] == "DENY"
    assert [code(unknown), code(wrong_method)] == [(404, "not_found"), (405, "bad_request")]


async def test_repeated_set_cookie_headers_reach_the_browser(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/v1/auth/cookies")
    assert response.headers.get_list("set-cookie") == [
        "agentos_at=a; HttpOnly; Path=/",
        "agentos_rt=r; HttpOnly; Path=/api/v1/auth",
    ]


async def test_cookies_a_module_sets_never_reach_another_caller(
    client: httpx.AsyncClient,
) -> None:
    await client.get("/api/v1/auth/cookies")
    client.cookies.clear()
    echo = await client.get("/api/v1/auth/echo")
    assert "cookie" not in echo.json()["headers"]


async def test_module_redirects_point_back_through_the_gateway(client: httpx.AsyncClient) -> None:
    moved = await client.get("/api/v1/auth/moved")
    elsewhere = await client.get("/api/v1/auth/elsewhere")
    assert (moved.status_code, moved.headers["location"]) == (
        307,
        "/api/v1/auth/cookies?next=1",
    )
    assert elsewhere.headers["location"] == "https://login.example/api/v1/auth/cookies"


async def test_readiness_reflects_identity_and_licensing(
    client: httpx.AsyncClient, stack: Stack
) -> None:
    ready = await client.get("/health/ready")
    await stack.stop("licensing")
    degraded = await client.get("/health/ready")

    assert (ready.status_code, ready.json()) == (
        200,
        {"status": "ready", "checks": {"identity": "ok", "licensing": "ok"}},
    )
    assert (degraded.status_code, degraded.json()["checks"]) == (
        503,
        {"identity": "ok", "licensing": "failed"},
    )
