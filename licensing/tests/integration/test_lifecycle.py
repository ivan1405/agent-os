"""Brief section 9 (Licensing): lifecycle for tenant A while tenant B stays denied."""

from datetime import timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest
from agentos_auth import EntitlementClient
from agentos_messaging.testing import InMemoryBroker
from agentos_service_kit import ApiError
from fastapi import FastAPI

from tests.conftest import OPERATOR, TENANT_A, TENANT_B, Tokens, bearer
from tests.integration.conftest import Clock, eventually

pytestmark = pytest.mark.integration
OPERATOR_ACTOR = f"user:{OPERATOR}"


class StaticServiceTokens:
    """Stands in for agentos_auth.ServiceTokenProvider: identity is out of scope here."""

    def __init__(self, token: str) -> None:
        self._token = token

    async def headers(self) -> dict[str, str]:
        return bearer(self._token)


def entitlement_client(app: FastAPI, tokens: Tokens) -> EntitlementClient:
    http = httpx.AsyncClient(transport=httpx.ASGITransport(app=app))
    return EntitlementClient("http://licensing", StaticServiceTokens(tokens.service()), http)  # type: ignore[arg-type]


async def status_of(client: EntitlementClient, tenant: UUID) -> str:
    return (await client.decision(tenant, "finops")).status


async def denied_code(client: EntitlementClient, tenant: UUID) -> tuple[int, str]:
    with pytest.raises(ApiError) as caught:
        await client.require(tenant, "finops")
    return caught.value.status, caught.value.code


async def test_grant_suspend_revoke_expire_reactivate_for_tenant_a_only(
    app: FastAPI,
    client: httpx.AsyncClient,
    tokens: Tokens,
    clock: Clock,
    broker: InMemoryBroker,
) -> None:
    operator = bearer(tokens.operator())
    decisions = entitlement_client(app, tokens)

    async def act(path: str, body: dict[str, Any] | None = None) -> dict[str, Any]:
        response = await client.post(path, json=body or {}, headers=operator)
        assert response.status_code in (200, 201), response.text
        return dict(response.json())

    assert (await status_of(decisions, TENANT_A), await status_of(decisions, TENANT_B)) == (
        "none",
        "none",
    )

    grant = await act(
        "/api/v1/licensing/grants",
        {"tenant_id": str(TENANT_A), "entitlement": "finops", "reason": "Synthetic trial"},
    )
    grant_path = f"/api/v1/licensing/grants/{grant['id']}"
    assert (grant["status"], grant["created_by"]) == ("active", OPERATOR_ACTOR)
    await decisions.require(TENANT_A, "finops")
    assert await denied_code(decisions, TENANT_B) == (403, "module_not_licensed")

    assert (await act(f"{grant_path}/suspend", {"reason": "Synthetic hold"}))["status"] == (
        "suspended"
    )
    assert await status_of(decisions, TENANT_A) == "suspended"
    assert await denied_code(decisions, TENANT_A) == (403, "module_not_licensed")

    assert (await act(f"{grant_path}/reactivate"))["status"] == "active"
    await decisions.require(TENANT_A, "finops")

    assert (await act(f"{grant_path}/revoke"))["status"] == "revoked"
    assert await status_of(decisions, TENANT_A) == "revoked"
    assert (await act(f"{grant_path}/reactivate"))["status"] == "active"

    expire_now = await client.patch(
        grant_path, json={"valid_until": clock.now.isoformat()}, headers=operator
    )
    assert expire_now.json()["status"] == "expired"
    assert await status_of(decisions, TENANT_A) == "expired"
    assert await denied_code(decisions, TENANT_A) == (403, "module_not_licensed")

    no_end = await client.post(f"{grant_path}/reactivate", json={}, headers=operator)
    assert (no_end.status_code, no_end.json()["error"]["code"]) == (422, "validation_failed")
    renewed_until = clock.now + timedelta(days=30)
    renewed = await act(f"{grant_path}/reactivate", {"valid_until": renewed_until.isoformat()})
    assert renewed["status"] == "active"
    await decisions.require(TENANT_A, "finops")

    clock.advance(days=31)
    assert await status_of(decisions, TENANT_A) == "expired"
    assert await app.state.service.expire_due() == 1
    assert await app.state.service.expire_due() == 0

    assert await status_of(decisions, TENANT_B) == "none"
    assert await denied_code(decisions, TENANT_B) == (403, "module_not_licensed")

    audit = await client.get(
        "/api/v1/licensing/audit", params={"tenant_id": str(TENANT_A)}, headers=operator
    )
    entries = audit.json()["items"]
    assert [(entry["action"], entry["to_status"]) for entry in entries] == [
        ("expired", "expired"),
        ("reactivated", "active"),
        ("expired", "expired"),
        ("reactivated", "active"),
        ("revoked", "revoked"),
        ("reactivated", "active"),
        ("suspended", "suspended"),
        ("granted", "active"),
    ]
    assert entries[0]["actor"] == "system:licensing"
    assert {entry["actor"] for entry in entries[1:]} == {OPERATOR_ACTOR}
    tenant_b_audit = await client.get(
        "/api/v1/licensing/audit", params={"tenant_id": str(TENANT_B)}, headers=operator
    )
    assert tenant_b_audit.json() == {"items": [], "next_cursor": None}

    await eventually(lambda: len(broker.published) == 8)
    assert [event.data["status"] for event in broker.published] == [
        "active",
        "suspended",
        "active",
        "revoked",
        "active",
        "expired",
        "active",
        "expired",
    ]
    assert {event.tenant_id for event in broker.published} == {TENANT_A}
    assert {event.data["grant_id"] for event in broker.published} == {grant["id"]}


async def test_licensing_outage_fails_closed_with_503(
    app: FastAPI, client: httpx.AsyncClient, tokens: Tokens
) -> None:
    created = await client.post(
        "/api/v1/licensing/grants",
        json={"tenant_id": str(TENANT_A), "entitlement": "finops"},
        headers=bearer(tokens.operator()),
    )
    assert created.status_code == 201
    await entitlement_client(app, tokens).require(TENANT_A, "finops")

    def unreachable(_: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("licensing is down")

    outages = [
        httpx.MockTransport(unreachable),
        httpx.MockTransport(lambda _: httpx.Response(500, json={"error": {"code": "internal"}})),
        httpx.MockTransport(lambda _: httpx.Response(200, json={"status": "maybe"})),
    ]
    for transport in outages:
        down = EntitlementClient(
            "http://licensing",
            StaticServiceTokens(tokens.service()),  # type: ignore[arg-type]
            httpx.AsyncClient(transport=transport),
        )
        with pytest.raises(ApiError) as caught:
            await down.require(TENANT_A, "finops")
        assert (caught.value.status, caught.value.code) == (503, "dependency_unavailable")
