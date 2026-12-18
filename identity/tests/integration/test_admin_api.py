import httpx
import pytest

from tests.integration.test_auth_api import bearer, login

pytestmark = pytest.mark.integration

GRACE = "a1000000-0000-4000-8000-000000000002"
ADA = "a1000000-0000-4000-8000-000000000001"
OMAR = "b2000000-0000-4000-8000-000000000002"


def code(response: httpx.Response) -> tuple[int, str]:
    return response.status_code, response.json()["error"]["code"]


async def headers_for(client: httpx.AsyncClient, email: str) -> dict[str, str]:
    session = await login(client, email)
    client.cookies.clear()
    return bearer(session)


async def test_members_are_scoped_to_the_active_tenant(client: httpx.AsyncClient) -> None:
    ada = await headers_for(client, "ada@northwind.example")
    maya = await headers_for(client, "maya@contoso.example")

    northwind = await client.get("/api/v1/identity/members", headers=ada)
    contoso = await client.get("/api/v1/identity/members", headers=maya)

    assert [(m["email"], m["role"]) for m in northwind.json()["items"]] == [
        ("ada@northwind.example", "admin"),
        ("alan@northwind.example", "viewer"),
        ("grace@northwind.example", "builder"),
        ("linus@both.example", "builder"),
    ]
    assert [(m["email"], m["role"]) for m in contoso.json()["items"]] == [
        ("linus@both.example", "viewer"),
        ("maya@contoso.example", "admin"),
        ("omar@contoso.example", "builder"),
    ]


async def test_member_cursor_is_bound_to_the_tenant(client: httpx.AsyncClient) -> None:
    ada = await headers_for(client, "ada@northwind.example")
    maya = await headers_for(client, "maya@contoso.example")

    first = await client.get("/api/v1/identity/members", params={"limit": 2}, headers=ada)
    cursor = first.json()["next_cursor"]
    second = await client.get(
        "/api/v1/identity/members", params={"limit": 2, "cursor": cursor}, headers=ada
    )
    foreign = await client.get(
        "/api/v1/identity/members", params={"limit": 2, "cursor": cursor}, headers=maya
    )

    assert [m["email"] for m in first.json()["items"]] == [
        "ada@northwind.example",
        "alan@northwind.example",
    ]
    assert [m["email"] for m in second.json()["items"]] == [
        "grace@northwind.example",
        "linus@both.example",
    ]
    assert second.json()["next_cursor"] is None
    assert foreign.status_code == 400


async def test_role_changes_stay_inside_the_tenant(client: httpx.AsyncClient) -> None:
    ada = await headers_for(client, "ada@northwind.example")
    maya = await headers_for(client, "maya@contoso.example")

    cross_tenant = await client.put(
        f"/api/v1/identity/members/{GRACE}", json={"role": "admin"}, headers=maya
    )
    assert cross_tenant.status_code == 404
    assert cross_tenant.json()["error"]["code"] == "not_found"

    demoted = await client.put(
        f"/api/v1/identity/members/{GRACE}", json={"role": "viewer"}, headers=ada
    )
    assert demoted.status_code == 200
    assert demoted.json()["role"] == "viewer"
    regrace = await login(client, "grace@northwind.example")
    assert regrace.json()["tenant"]["role"] == "viewer"

    restored = await client.put(
        f"/api/v1/identity/members/{GRACE}", json={"role": "builder"}, headers=ada
    )
    assert restored.json()["role"] == "builder"


async def test_a_demoted_admin_loses_admin_writes_before_the_token_expires(
    client: httpx.AsyncClient,
) -> None:
    ada = await headers_for(client, "ada@northwind.example")
    promoted = await client.put(
        f"/api/v1/identity/members/{GRACE}", json={"role": "admin"}, headers=ada
    )
    grace = await headers_for(client, "grace@northwind.example")
    demoted = await client.put(
        f"/api/v1/identity/members/{ADA}", json={"role": "builder"}, headers=grace
    )

    restore_self = await client.put(
        f"/api/v1/identity/members/{ADA}", json={"role": "admin"}, headers=ada
    )
    approvals = await client.put(
        "/api/v1/tenants/current/approval-requirements",
        json={"required_actions": ["agent.list"]},
        headers=ada,
    )
    restored = await client.put(
        f"/api/v1/identity/members/{ADA}", json={"role": "admin"}, headers=grace
    )
    stepped_down = await client.put(
        f"/api/v1/identity/members/{GRACE}", json={"role": "builder"}, headers=grace
    )

    assert [response.status_code for response in (promoted, demoted, restored, stepped_down)] == [
        200,
        200,
        200,
        200,
    ]
    assert [code(restore_self), code(approvals)] == [(403, "forbidden"), (403, "forbidden")]


async def test_last_admin_cannot_be_demoted(client: httpx.AsyncClient) -> None:
    ada = await headers_for(client, "ada@northwind.example")
    response = await client.put(
        f"/api/v1/identity/members/{ADA}", json={"role": "builder"}, headers=ada
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "conflict"


async def test_non_admins_cannot_manage_members(client: httpx.AsyncClient) -> None:
    omar = await headers_for(client, "omar@contoso.example")
    listing = await client.get("/api/v1/identity/members", headers=omar)
    change = await client.put(
        f"/api/v1/identity/members/{OMAR}", json={"role": "admin"}, headers=omar
    )
    assert (listing.status_code, change.status_code) == (403, 403)


async def test_operator_lists_tenants_but_not_members(client: httpx.AsyncClient) -> None:
    operator = await headers_for(client, "operator@agentos.example")
    ada = await headers_for(client, "ada@northwind.example")

    tenants = await client.get("/api/v1/identity/tenants", headers=operator)
    assert [(t["slug"], t["member_count"]) for t in tenants.json()["items"]] == [
        ("contoso", 3),
        ("northwind", 4),
    ]
    assert (await client.get("/api/v1/identity/tenants", headers=ada)).status_code == 403
    assert (await client.get("/api/v1/identity/members", headers=operator)).status_code == 403
