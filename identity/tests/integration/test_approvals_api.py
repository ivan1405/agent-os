import httpx
import pytest

from tests.conftest import SERVICE_SECRETS
from tests.integration.test_admin_api import headers_for
from tests.integration.test_auth_api import CONTOSO, NORTHWIND

pytestmark = pytest.mark.integration
CURRENT = "/api/v1/tenants/current/approval-requirements"


def internal(tenant: str) -> str:
    return f"/internal/v1/tenants/{tenant}/approval-requirements"


async def service_headers(client: httpx.AsyncClient, service_id: str) -> dict[str, str]:
    response = await client.post(
        "/internal/v1/service-tokens",
        json={"service_id": service_id, "secret": SERVICE_SECRETS[service_id]},
    )
    assert response.status_code == 200
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


async def test_tenant_admin_reads_and_replaces_approval_requirements(
    client: httpx.AsyncClient,
) -> None:
    ada = await headers_for(client, "ada@northwind.example")
    maya = await headers_for(client, "maya@contoso.example")
    grace = await headers_for(client, "grace@northwind.example")
    try:
        initial = await client.get(CURRENT, headers=ada)
        assert initial.json() == {"tenant_id": NORTHWIND, "required_actions": []}

        spoofed = {**ada, "X-Tenant-Id": CONTOSO, "X-Role": "admin"}
        body = {"required_actions": ["agent.list", "agent.distribute", "agent.distribute"]}
        updated = await client.put(CURRENT, json=body, headers=spoofed)
        assert updated.json() == {
            "tenant_id": NORTHWIND,
            "required_actions": ["agent.distribute", "agent.list"],
        }
        assert (await client.get(CURRENT, headers=ada)).json()["required_actions"] == [
            "agent.distribute",
            "agent.list",
        ]
        assert (await client.get(CURRENT, headers=maya)).json() == {
            "tenant_id": CONTOSO,
            "required_actions": [],
        }

        invalid = await client.put(
            CURRENT, json={"required_actions": ["agent.delete"]}, headers=ada
        )
        assert (invalid.status_code, invalid.json()["error"]["code"]) == (422, "validation_failed")
        assert (await client.get(CURRENT, headers=grace)).status_code == 403
        denied = await client.put(CURRENT, json={"required_actions": []}, headers=grace)
        assert denied.status_code == 403
    finally:
        await client.put(CURRENT, json={"required_actions": []}, headers=ada)


async def test_listed_services_read_any_tenant_requirements(client: httpx.AsyncClient) -> None:
    ada = await headers_for(client, "ada@northwind.example")
    try:
        await client.put(CURRENT, json={"required_actions": ["agent.execute"]}, headers=ada)
        governance = await service_headers(client, "governance")

        northwind = await client.get(internal(NORTHWIND), headers=governance)
        assert northwind.json() == {"tenant_id": NORTHWIND, "required_actions": ["agent.execute"]}
        contoso = await client.get(internal(CONTOSO), headers=governance)
        assert contoso.json() == {"tenant_id": CONTOSO, "required_actions": []}
        unknown = await client.get(
            internal("9e000000-0000-4000-8000-000000000000"), headers=governance
        )
        assert (unknown.status_code, unknown.json()["error"]["code"]) == (404, "not_found")

        licensing = await service_headers(client, "licensing")
        assert (await client.get(internal(NORTHWIND), headers=licensing)).status_code == 403
        assert (await client.get(internal(NORTHWIND), headers=ada)).status_code == 403
        assert (await client.get(internal(NORTHWIND))).status_code == 401
    finally:
        await client.put(CURRENT, json={"required_actions": []}, headers=ada)
