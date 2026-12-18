"""HTTP behaviour that is decided before the database is touched (the database is unreachable)."""

from uuid import UUID

import httpx

from tests.conftest import ADA, ALAN, CONTOSO, GRACE, NORTHWIND, FakePlatform, FakeRequirements

API = "/api/v1/governance"
AGENT = "7a1b2c3d-0000-4000-8000-00000000000a"
APPROVAL = "a9000000-0000-4000-8000-000000000001"
REQUEST = {"agent_id": AGENT, "agent_version": 1, "action": "agent.distribute", "scope": "general"}


def decision_query(tenant: UUID) -> dict[str, object]:
    return {
        "tenant_id": str(tenant),
        "agent_id": AGENT,
        "agent_version": 2,
        "action": "agent.distribute",
        "scope": "mcp",
    }


async def test_live_needs_no_dependency_and_ready_reports_the_database(
    client: httpx.AsyncClient,
) -> None:
    live = await client.get("/health/live")
    assert (live.status_code, live.json()) == (200, {"status": "ok"})
    ready = await client.get("/health/ready")
    assert ready.status_code == 503
    assert ready.json()["status"] == "not_ready"


async def test_sign_in_is_required(client: httpx.AsyncClient) -> None:
    response = await client.get(f"{API}/policies", headers={"X-Correlation-Id": "corr-gov-1"})
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"
    assert response.headers["x-correlation-id"] == "corr-gov-1"


async def test_roles_follow_the_manifest(client: httpx.AsyncClient, platform: FakePlatform) -> None:
    viewer = platform.user(ALAN, NORTHWIND, "viewer")
    builder = platform.user(GRACE, NORTHWIND, "builder")
    attempts = [
        await client.post(f"{API}/approvals", json=REQUEST, headers=viewer),
        await client.post(
            f"{API}/approvals/{APPROVAL}/decision", json={"decision": "approved"}, headers=builder
        ),
        await client.post(
            f"{API}/policies", json={"name": "p", "action": "agent.execute"}, headers=builder
        ),
        await client.get(f"{API}/audit", headers=builder),
    ]
    assert [(r.status_code, r.json()["error"]["code"]) for r in attempts] == [
        (403, "forbidden")
    ] * 4


async def test_public_routes_need_the_governance_license(
    client: httpx.AsyncClient, platform: FakePlatform
) -> None:
    admin = platform.user(ADA, NORTHWIND, "admin")
    platform.licenses[(NORTHWIND, "governance")] = "expired"
    expired = await client.get(f"{API}/policies", headers=admin)
    assert (expired.status_code, expired.json()["error"]["code"]) == (403, "module_not_licensed")
    platform.licensing_down = True
    down = await client.get(f"{API}/policies", headers=admin)
    assert (down.status_code, down.json()["error"]["code"]) == (503, "dependency_unavailable")


async def test_requirements_come_from_core(
    client: httpx.AsyncClient, platform: FakePlatform
) -> None:
    response = await client.get(
        f"{API}/requirements", headers=platform.user(ALAN, NORTHWIND, "viewer")
    )
    assert response.json() == {
        "tenant_id": str(NORTHWIND),
        "required_actions": ["agent.distribute"],
        "source": "static",
    }


async def test_validation_errors_use_the_shared_envelope(
    client: httpx.AsyncClient, platform: FakePlatform
) -> None:
    response = await client.post(
        f"{API}/approvals",
        json={**REQUEST, "agent_version": 0},
        headers=platform.user(GRACE, NORTHWIND, "builder"),
    )
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_failed"


async def test_decision_api_is_for_named_services_only(
    client: httpx.AsyncClient, platform: FakePlatform
) -> None:
    for headers in (platform.user(ADA, NORTHWIND, "admin"), platform.service("studio")):
        response = await client.post(
            "/internal/v1/decisions", json=decision_query(NORTHWIND), headers=headers
        )
        assert (response.status_code, response.json()["error"]["code"]) == (403, "forbidden")


async def test_tenant_without_the_rule_keeps_its_ordinary_flow(
    client: httpx.AsyncClient, platform: FakePlatform
) -> None:
    platform.licensing_down = True
    response = await client.post(
        "/internal/v1/decisions",
        json=decision_query(CONTOSO),
        headers=platform.service("distribution"),
    )
    body = response.json()
    assert response.status_code == 200
    assert {k: body[k] for k in ("allowed", "required", "reason", "approval_id")} == {
        "allowed": True,
        "required": False,
        "reason": "not_required",
        "approval_id": None,
    }
    assert platform.licensing_calls == 0


async def test_unlicensed_governance_denies_tenants_that_require_approval(
    client: httpx.AsyncClient, platform: FakePlatform
) -> None:
    platform.licenses[(NORTHWIND, "governance")] = "suspended"
    response = await client.post(
        "/internal/v1/decisions",
        json=decision_query(NORTHWIND),
        headers=platform.service("runtime"),
    )
    body = response.json()
    assert (response.status_code, body["allowed"], body["required"], body["reason"]) == (
        200,
        False,
        True,
        "governance_unlicensed",
    )


async def test_dependency_outages_fail_closed(
    client: httpx.AsyncClient, platform: FakePlatform, requirements: FakeRequirements
) -> None:
    caller = platform.service("distribution")
    platform.licensing_down = True
    licensing = await client.post(
        "/internal/v1/decisions", json=decision_query(NORTHWIND), headers=caller
    )
    requirements.down = True
    core = await client.post("/internal/v1/decisions", json=decision_query(CONTOSO), headers=caller)
    assert [(r.status_code, r.json()["error"]["code"]) for r in (licensing, core)] == [
        (503, "dependency_unavailable"),
        (503, "dependency_unavailable"),
    ]
