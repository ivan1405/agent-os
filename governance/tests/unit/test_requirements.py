from uuid import UUID

import httpx
import pytest

from agentos_governance.adapters.requirements import (
    IdentityApprovalRequirements,
    StaticApprovalRequirements,
)
from agentos_governance.application.ports import PortUnavailableError
from agentos_governance.domain.model import GovernedAction
from agentos_governance.settings import Settings, parse_static_requirements

TENANT = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")


class Tokens:
    async def headers(self) -> dict[str, str]:
        return {"Authorization": "Bearer service-token"}


def identity(handler: httpx.MockTransport) -> IdentityApprovalRequirements:
    return IdentityApprovalRequirements(
        "http://identity:8000", Tokens(), httpx.AsyncClient(transport=handler)
    )


async def test_reads_core_setting_with_service_token() -> None:
    seen: list[tuple[str, str | None]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        seen.append((request.url.path, request.headers.get("authorization")))
        return httpx.Response(
            200,
            json={"tenant_id": str(TENANT), "required_actions": ["agent.distribute", "agent.fly"]},
        )

    actions = await identity(httpx.MockTransport(handle)).required_actions(TENANT)
    assert actions == frozenset({GovernedAction.DISTRIBUTE})
    assert seen == [
        (f"/internal/v1/tenants/{TENANT}/approval-requirements", "Bearer service-token")
    ]


@pytest.mark.parametrize(
    "response",
    [httpx.Response(500), httpx.Response(404), httpx.Response(200, json={"actions": []})],
)
async def test_any_identity_failure_is_unavailable(response: httpx.Response) -> None:
    adapter = identity(httpx.MockTransport(lambda _: response))
    with pytest.raises(PortUnavailableError):
        await adapter.required_actions(TENANT)


async def test_static_fake_defaults_to_no_requirement() -> None:
    fake = StaticApprovalRequirements(
        parse_static_requirements(f'{{"{TENANT}": ["agent.distribute", "agent.execute"]}}')
    )
    assert await fake.required_actions(TENANT) == frozenset(
        {GovernedAction.DISTRIBUTE, GovernedAction.EXECUTE}
    )
    assert await fake.required_actions(UUID(int=7)) == frozenset()


def test_static_requirements_are_refused_in_production() -> None:
    with pytest.raises(ValueError, match="local development only"):
        Settings.from_env(
            {"AGENTOS_ENV": "production", "AGENTOS_GOVERNANCE_REQUIREMENTS_SOURCE": "static"}
        )
    settings = Settings.from_env({"AGENTOS_DATABASE_PORT": "6543"})
    assert (settings.requirements_source, settings.database_port) == ("identity", 6543)
