from datetime import timedelta
from uuid import UUID, uuid4

import httpx
import pytest
from fastapi import FastAPI

from agentos_licensing.config import Settings
from agentos_licensing.main import create_app
from tests.conftest import ADMIN_B, TENANT_A, TENANT_B, VIEWER_A, Tokens, bearer
from tests.integration.conftest import Clock, in_memory

pytestmark = pytest.mark.integration
GRANTS = "/api/v1/licensing/grants"


async def grant(
    client: httpx.AsyncClient, tokens: Tokens, tenant: UUID, entitlement: str, **extra: object
) -> httpx.Response:
    return await client.post(
        GRANTS,
        json={"tenant_id": str(tenant), "module": entitlement, **extra},
        headers=bearer(tokens.operator()),
    )


async def test_internal_decision_requires_a_service_token(
    client: httpx.AsyncClient, tokens: Tokens
) -> None:
    path = f"/internal/v1/entitlements/{TENANT_A}/finops"
    assert (await client.get(path)).status_code == 401
    for user_token in (tokens.user(), tokens.operator()):
        response = await client.get(path, headers=bearer(user_token))
        assert (response.status_code, response.json()["error"]["code"]) == (403, "forbidden")
    unknown = await client.get(path, headers=bearer(tokens.service("unlisted-module")))
    assert unknown.status_code == 403
    for caller in ("governance", "api-gateway"):
        response = await client.get(path, headers=bearer(tokens.service(caller)))
        assert response.json() == {"status": "none", "valid_until": None, "limits": {}}
    invalid = await client.get(
        f"/internal/v1/entitlements/{TENANT_A}/Not_A_Module", headers=bearer(tokens.service())
    )
    assert invalid.status_code == 422


async def test_tenant_admin_view_ignores_spoofed_headers(
    client: httpx.AsyncClient, tokens: Tokens, clock: Clock
) -> None:
    until = clock.now + timedelta(days=10)
    assert (
        await grant(
            client,
            tokens,
            TENANT_A,
            "finops",
            valid_until=until.isoformat(),
            limits={"monthly_budget_usd": "1250.50"},
        )
    ).status_code == 201
    spoofed = {
        **bearer(tokens.user()),
        "X-Tenant-Id": str(TENANT_B),
        "X-Role": "operator",
        "X-User-Id": ADMIN_B,
    }
    response = await client.get("/api/v1/licensing/tenant", headers=spoofed)
    assert response.status_code == 200
    body = response.json()
    assert body["tenant_id"] == str(TENANT_A)
    assert [(item["entitlement"], item["status"]) for item in body["modules"]] == [
        ("evaluations", "none"),
        ("finops", "active"),
        ("governance", "none"),
    ]
    finops = body["modules"][1]
    assert finops["limits"] == {"monthly_budget_usd": "1250.50"}
    assert finops["name"] == "FinOps"

    other = await client.get(
        "/api/v1/licensing/tenant", headers=bearer(tokens.user(ADMIN_B, tenant=TENANT_B))
    )
    assert [item["status"] for item in other.json()["modules"]] == ["none", "none", "none"]

    viewer = await client.get(
        "/api/v1/licensing/tenant",
        headers={**bearer(tokens.user(VIEWER_A, role="viewer")), "X-Role": "admin"},
    )
    assert viewer.status_code == 403


async def test_grant_management_is_operator_only(client: httpx.AsyncClient, tokens: Tokens) -> None:
    admin = {**bearer(tokens.user()), "X-Principal-Operator": "true"}
    created = await client.post(
        GRANTS, json={"tenant_id": str(TENANT_A), "module": "finops"}, headers=admin
    )
    assert created.status_code == 403
    for path in (GRANTS, "/api/v1/licensing/plans", "/api/v1/licensing/audit"):
        assert (await client.get(path, headers=admin)).status_code == 403
    service = await client.get(GRANTS, headers=bearer(tokens.service()))
    assert service.status_code == 403
    assert (await client.get(GRANTS)).status_code == 401


async def test_grant_validation(client: httpx.AsyncClient, tokens: Tokens, clock: Clock) -> None:
    unknown = await grant(client, tokens, TENANT_A, "billing")
    assert unknown.status_code == 422
    assert unknown.json()["error"]["details"] == [
        {"field": "entitlement", "issue": "not a licensable module: billing"}
    ]
    past = await grant(
        client, tokens, TENANT_A, "finops", valid_until=(clock.now - timedelta(days=1)).isoformat()
    )
    assert past.status_code == 422
    inverted = await grant(
        client,
        tokens,
        TENANT_A,
        "finops",
        valid_from=(clock.now + timedelta(days=2)).isoformat(),
        valid_until=(clock.now + timedelta(days=1)).isoformat(),
    )
    assert inverted.status_code == 422
    negative = await grant(client, tokens, TENANT_A, "finops", limits={"max_agents": "-1"})
    assert negative.status_code == 422
    naive = await grant(client, tokens, TENANT_A, "finops", valid_until="2027-01-01T00:00:00")
    assert naive.status_code == 422

    assert (await grant(client, tokens, TENANT_A, "finops")).status_code == 201
    duplicate = await grant(client, tokens, TENANT_A, "finops")
    assert (duplicate.status_code, duplicate.json()["error"]["code"]) == (409, "conflict")
    assert (await grant(client, tokens, TENANT_B, "finops")).status_code == 201


async def test_future_grant_is_not_active_until_it_starts(
    client: httpx.AsyncClient, tokens: Tokens, clock: Clock
) -> None:
    starts = clock.now + timedelta(hours=1)
    created = await grant(client, tokens, TENANT_A, "governance", valid_from=starts.isoformat())
    assert created.json()["status"] == "none"
    path = f"/internal/v1/entitlements/{TENANT_A}/governance"
    service = bearer(tokens.service())
    assert (await client.get(path, headers=service)).json()["status"] == "none"
    clock.advance(hours=1)
    assert (await client.get(path, headers=service)).json()["status"] == "active"


async def test_plans_supply_default_limits(client: httpx.AsyncClient, tokens: Tokens) -> None:
    operator = bearer(tokens.operator())
    plan = {
        "id": "team",
        "name": "Team",
        "entitlements": ["finops", "evaluations"],
        "limits": {"max_agents": 10, "monthly_budget_usd": "250.00"},
    }
    created = await client.post("/api/v1/licensing/plans", json=plan, headers=operator)
    assert created.status_code == 201
    assert created.json()["entitlements"] == ["evaluations", "finops"]
    assert created.json()["limits"] == {"max_agents": "10", "monthly_budget_usd": "250.00"}
    again = await client.post("/api/v1/licensing/plans", json=plan, headers=operator)
    assert again.status_code == 409
    bad = await client.post(
        "/api/v1/licensing/plans",
        json={"id": "bad", "name": "Bad", "entitlements": ["billing"]},
        headers=operator,
    )
    assert bad.status_code == 422

    outside = await grant(client, tokens, TENANT_A, "governance", plan_id="team")
    assert outside.json()["error"]["details"] == [
        {"field": "plan_id", "issue": "the plan does not include this module"}
    ]
    missing = await grant(client, tokens, TENANT_A, "finops", plan_id="enterprise")
    assert missing.status_code == 422
    created_grant = await grant(
        client, tokens, TENANT_A, "finops", plan_id="team", limits={"max_agents": "25"}
    )
    assert created_grant.json()["limits"] == {"max_agents": "25"}

    decision_path = f"/internal/v1/entitlements/{TENANT_A}/finops"
    service = bearer(tokens.service())
    decision = (await client.get(decision_path, headers=service)).json()
    assert decision["limits"] == {"max_agents": "25", "monthly_budget_usd": "250.00"}

    updated = await client.put(
        "/api/v1/licensing/plans/team",
        json={"name": "Team", "entitlements": ["finops"], "limits": {"monthly_budget_usd": "300"}},
        headers=operator,
    )
    assert updated.status_code == 200
    decision = (await client.get(decision_path, headers=service)).json()
    assert decision["limits"] == {"max_agents": "25", "monthly_budget_usd": "300"}
    view = await client.get("/api/v1/licensing/tenant", headers=bearer(tokens.user()))
    finops = next(item for item in view.json()["modules"] if item["entitlement"] == "finops")
    assert finops["plan"] == {"id": "team", "name": "Team"}
    missing_plan = await client.put(
        "/api/v1/licensing/plans/enterprise",
        json={"name": "Enterprise", "entitlements": []},
        headers=operator,
    )
    assert missing_plan.status_code == 404
    plans = await client.get("/api/v1/licensing/plans", headers=operator)
    assert [item["id"] for item in plans.json()] == ["team"]
    modules = await client.get("/api/v1/licensing/modules", headers=operator)
    assert [item["entitlement"] for item in modules.json()] == [
        "evaluations",
        "finops",
        "governance",
    ]


async def test_listing_is_paginated_and_cursors_are_bound_to_the_filter(
    client: httpx.AsyncClient, tokens: Tokens, clock: Clock
) -> None:
    operator = bearer(tokens.operator())
    for entitlement in ("finops", "evaluations", "governance"):
        clock.advance(seconds=1)
        assert (await grant(client, tokens, TENANT_A, entitlement)).status_code == 201
    assert (await grant(client, tokens, TENANT_B, "finops")).status_code == 201

    first = await client.get(
        GRANTS, params={"tenant_id": str(TENANT_A), "limit": 2}, headers=operator
    )
    page = first.json()
    assert [item["entitlement"] for item in page["items"]] == ["finops", "evaluations"]
    second = await client.get(
        GRANTS,
        params={"tenant_id": str(TENANT_A), "limit": 2, "cursor": page["next_cursor"]},
        headers=operator,
    )
    assert [item["entitlement"] for item in second.json()["items"]] == ["governance"]
    assert second.json()["next_cursor"] is None
    crossed = await client.get(
        GRANTS,
        params={"tenant_id": str(TENANT_B), "limit": 2, "cursor": page["next_cursor"]},
        headers=operator,
    )
    assert (crossed.status_code, crossed.json()["error"]["code"]) == (400, "bad_request")
    everyone = await client.get(GRANTS, headers=operator)
    assert len(everyone.json()["items"]) == 4

    one = page["items"][0]
    fetched = await client.get(f"{GRANTS}/{one['id']}", headers=operator)
    assert fetched.json()["tenant_id"] == str(TENANT_A)
    assert (await client.get(f"{GRANTS}/{uuid4()}", headers=operator)).status_code == 404
    assert (
        await client.post(f"{GRANTS}/{uuid4()}/suspend", json={}, headers=operator)
    ).status_code == 404


async def test_changes_and_transitions_respect_status(
    client: httpx.AsyncClient, tokens: Tokens
) -> None:
    operator = bearer(tokens.operator())
    created = (await grant(client, tokens, TENANT_A, "finops")).json()
    path = f"{GRANTS}/{created['id']}"
    limits = await client.patch(path, json={"limits": {"max_runs": "100"}}, headers=operator)
    assert limits.json()["limits"] == {"max_runs": "100"}
    assert (await client.post(f"{path}/reactivate", json={}, headers=operator)).status_code == 409
    assert (await client.post(f"{path}/suspend", json={}, headers=operator)).status_code == 200
    assert (await client.post(f"{path}/suspend", json={}, headers=operator)).status_code == 409
    blocked = await client.patch(path, json={"limits": {}}, headers=operator)
    assert (blocked.status_code, blocked.json()["error"]["code"]) == (409, "conflict")
    unknown_field = await client.patch(path, json={"status": "active"}, headers=operator)
    assert unknown_field.status_code == 422


async def test_readiness_reports_database_and_broker(client: httpx.AsyncClient) -> None:
    response = await client.get("/health/ready")
    assert response.status_code == 200
    assert (await client.get("/health/live")).status_code == 200


async def test_database_outage_answers_500_not_a_decision(
    settings: Settings, tokens: Tokens, broker: object
) -> None:
    broken = Settings(
        **{
            **settings.__dict__,
            "database_url": settings.database_url.set(port=1, host="127.0.0.1"),
        }
    )
    app: FastAPI = create_app(broken, connect=in_memory(broker), http=tokens.http())  # type: ignore[arg-type]
    async with (
        app.router.lifespan_context(app),
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://l",
        ) as client,
    ):
        response = await client.get(
            f"/internal/v1/entitlements/{TENANT_A}/finops", headers=bearer(tokens.service())
        )
        assert (response.status_code, response.json()["error"]["code"]) == (500, "internal_error")
        assert (await client.get("/health/ready")).status_code == 503


async def test_suspend_and_revoke_accept_an_empty_body(
    client: httpx.AsyncClient, tokens: Tokens
) -> None:
    operator = bearer(tokens.operator())
    created = (await grant(client, tokens, TENANT_B, "finops")).json()
    path = f"{GRANTS}/{created['id']}"
    suspended = await client.post(f"{path}/suspend", headers=operator)
    revoked = await client.post(f"{path}/revoke", headers=operator)
    assert [
        (suspended.status_code, suspended.json()["status"], suspended.json()["reason"]),
        (revoked.status_code, revoked.json()["status"], revoked.json()["reason"]),
    ] == [(200, "suspended", None), (200, "revoked", None)]


async def test_limit_values_are_strict(client: httpx.AsyncClient, tokens: Tokens) -> None:
    operator = bearer(tokens.operator())
    issues = []
    for value in (True, 2.0, "1E+1000000"):
        response = await client.post(
            "/api/v1/licensing/plans",
            json={"id": "strict", "name": "Strict", "limits": {"max_agents": value}},
            headers=operator,
        )
        issues.append(response.status_code)
    listed = await client.get("/api/v1/licensing/plans", headers=operator)

    assert issues == [422, 422, 422]
    assert "strict" not in [plan["id"] for plan in listed.json()]


async def test_a_plan_that_drops_a_module_keeps_its_grants_editable(
    client: httpx.AsyncClient, tokens: Tokens
) -> None:
    operator = bearer(tokens.operator())
    plan = {"id": "solo", "name": "Solo", "entitlements": ["finops"]}
    assert (await client.post("/api/v1/licensing/plans", json=plan, headers=operator)).is_success
    created = await grant(client, tokens, TENANT_A, "finops", plan_id="solo")
    grant_path = f"/api/v1/licensing/grants/{created.json()['id']}"
    dropped = await client.put(
        "/api/v1/licensing/plans/solo",
        json={"name": "Solo", "entitlements": []},
        headers=operator,
    )

    limits_only = await client.patch(
        grant_path, json={"limits": {"max_agents": "5"}}, headers=operator
    )
    same_plan = await client.patch(grant_path, json={"plan_id": "solo"}, headers=operator)

    assert dropped.status_code == 200
    assert (limits_only.status_code, limits_only.json()["limits"]) == (200, {"max_agents": "5"})
    assert (same_plan.status_code, same_plan.json()["error"]["details"]) == (
        422,
        [{"field": "plan_id", "issue": "the plan does not include this module"}],
    )
