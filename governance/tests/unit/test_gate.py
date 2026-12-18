import json
from uuid import UUID

import httpx

from agentos_governance.client import ApprovalGate
from agentos_governance.domain.model import GovernedAction
from tests.conftest import CONTOSO, NORTHWIND, FakeRequirements

AGENT = UUID("7a1b2c3d-0000-4000-8000-00000000000a")
APPROVAL = UUID("a9000000-0000-4000-8000-000000000001")


class Tokens:
    async def headers(self) -> dict[str, str]:
        return {"Authorization": "Bearer distribution-token"}


def gate(requirements: FakeRequirements, handler: httpx.MockTransport) -> ApprovalGate:
    return ApprovalGate(
        requirements, "http://governance:8000", Tokens(), httpx.AsyncClient(transport=handler)
    )


def refuse(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectError("governance is down", request=request)


async def check(g: ApprovalGate, tenant: UUID) -> tuple[bool, int, str]:
    result = await g.check(
        tenant_id=tenant,
        agent_id=AGENT,
        agent_version=2,
        action=GovernedAction.DISTRIBUTE,
        scope="mcp",
    )
    return result.allowed, result.status, result.reason


async def test_outage_denies_only_tenants_that_require_approval(
    requirements: FakeRequirements,
) -> None:
    down = gate(requirements, httpx.MockTransport(refuse))
    assert await check(down, NORTHWIND) == (False, 503, "governance_unavailable")
    assert await check(down, CONTOSO) == (True, 200, "not_required")


async def test_core_outage_denies() -> None:
    requirements = FakeRequirements()
    requirements.down = True
    g = gate(requirements, httpx.MockTransport(refuse))
    assert await check(g, CONTOSO) == (False, 503, "core_unavailable")


async def test_sends_the_exact_version_query_and_follows_the_answer(
    requirements: FakeRequirements,
) -> None:
    sent: list[dict[str, object]] = []
    answers = iter(
        [
            {"allowed": True, "required": True, "reason": "approved", "approval_id": str(APPROVAL)},
            {"allowed": False, "required": True, "reason": "approval_not_for_version"},
        ]
    )

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/internal/v1/decisions"
        assert request.headers["authorization"] == "Bearer distribution-token"
        sent.append(json.loads(request.content))
        return httpx.Response(200, json=next(answers))

    g = gate(requirements, httpx.MockTransport(handle))
    allowed = await g.check(
        tenant_id=NORTHWIND,
        agent_id=AGENT,
        agent_version=2,
        action=GovernedAction.DISTRIBUTE,
        scope="mcp",
        digest="sha256:" + "2" * 64,
        approval_id=APPROVAL,
    )
    assert (allowed.allowed, allowed.status, allowed.approval_id) == (True, 200, APPROVAL)
    assert await check(g, NORTHWIND) == (False, 403, "approval_not_for_version")
    assert sent[0] == {
        "tenant_id": str(NORTHWIND),
        "agent_id": str(AGENT),
        "agent_version": 2,
        "action": "agent.distribute",
        "scope": "mcp",
        "digest": "sha256:" + "2" * 64,
        "approval_id": str(APPROVAL),
    }


async def test_non_200_or_garbage_denies(requirements: FakeRequirements) -> None:
    for response in (
        httpx.Response(500),
        httpx.Response(403, json={"allowed": True}),
        httpx.Response(200, text="not json"),
    ):
        g = gate(requirements, httpx.MockTransport(lambda _, r=response: r))
        assert await check(g, NORTHWIND) == (False, 503, "governance_unavailable")
