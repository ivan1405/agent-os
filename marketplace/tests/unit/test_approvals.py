import json
from pathlib import Path
from typing import Any
from uuid import UUID

import httpx
import pytest
import yaml
from jsonschema import Draft202012Validator, FormatChecker
from referencing import Registry
from referencing.jsonschema import DRAFT202012

from agentos_marketplace.adapters.approvals import (
    GovernanceApprovalGate,
    IdentityApprovalRequirements,
    StaticApprovalRequirements,
)
from agentos_marketplace.application.ports import GateResult
from tests.conftest import CONTOSO, NORTHWIND

AGENT = UUID("7a1b2c3d-0000-4000-8000-00000000000a")
DIGEST = "sha256:" + "a" * 64
GOVERNANCE_CONTRACT = (
    Path(__file__).resolve().parents[3] / "contracts/http/governance/v1/openapi.yaml"
)


class Tokens:
    async def headers(self) -> dict[str, str]:
        return {"Authorization": "Bearer svc"}


def gate(handler: Any) -> GovernanceApprovalGate:
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    requirements = IdentityApprovalRequirements("http://identity", Tokens(), http)
    return GovernanceApprovalGate(requirements, "http://governance", Tokens(), http)


def identity_and_governance(
    required: list[str], decision: httpx.Response | Exception, seen: list[dict[str, Any]]
) -> Any:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "identity":
            assert request.url.path == f"/internal/v1/tenants/{NORTHWIND}/approval-requirements"
            return httpx.Response(200, json={"required_actions": required})
        seen.append(json.loads(request.content))
        if isinstance(decision, Exception):
            raise decision
        return decision

    return handler


async def test_tenants_without_the_rule_never_call_governance() -> None:
    seen: list[dict[str, Any]] = []
    result = await gate(
        identity_and_governance(["agent.execute"], httpx.Response(500), seen)
    ).check_listing(NORTHWIND, AGENT, 3, DIGEST)
    assert result == GateResult(allowed=True, required=False, status=200, reason="not_required")
    assert seen == []


@pytest.mark.parametrize(
    ("decision", "expected"),
    [
        (
            httpx.Response(200, json={"allowed": True, "reason": "approved"}),
            GateResult(True, True, 200, "approved"),
        ),
        (
            httpx.Response(200, json={"allowed": False, "reason": "digest_mismatch"}),
            GateResult(False, True, 403, "digest_mismatch"),
        ),
        (
            httpx.Response(503, json={"error": {}}),
            GateResult(False, True, 503, "governance_unavailable"),
        ),
        (
            httpx.Response(200, text="not json"),
            GateResult(False, True, 503, "governance_unavailable"),
        ),
        (httpx.ConnectError("refused"), GateResult(False, True, 503, "governance_unavailable")),
    ],
)
async def test_required_tenants_follow_governance_and_fail_closed(
    decision: httpx.Response | Exception, expected: GateResult
) -> None:
    seen: list[dict[str, Any]] = []
    result = await gate(identity_and_governance(["agent.list"], decision, seen)).check_listing(
        NORTHWIND, AGENT, 3, DIGEST
    )
    assert result == expected
    assert seen == [
        {
            "tenant_id": str(NORTHWIND),
            "agent_id": str(AGENT),
            "agent_version": 3,
            "action": "agent.list",
            "scope": "general",
            "digest": DIGEST,
            "approval_id": None,
        }
    ]


async def test_unreadable_core_setting_denies() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"required_actions": "agent.list"})

    result = await gate(handler).check_listing(NORTHWIND, AGENT, 1, DIGEST)
    assert result == GateResult(False, True, 503, "core_unavailable")


async def test_static_requirements_for_local_development() -> None:
    static = StaticApprovalRequirements.from_json(json.dumps({str(NORTHWIND): ["agent.list"]}))
    assert await static.required_actions(NORTHWIND) == frozenset({"agent.list"})
    assert await static.required_actions(CONTOSO) == frozenset()


@pytest.mark.skipif(not GOVERNANCE_CONTRACT.exists(), reason="governance contract not merged yet")
def test_decision_query_matches_the_governance_contract() -> None:
    document = yaml.safe_load(GOVERNANCE_CONTRACT.read_text())
    uri = "urn:agentos:governance-openapi"
    registry: Registry[Any] = Registry().with_resource(uri, DRAFT202012.create_resource(document))
    validator = Draft202012Validator(
        {"$ref": f"{uri}#/components/schemas/DecisionQuery"},
        registry=registry,
        format_checker=FormatChecker(),
    )
    validator.validate(
        {
            "tenant_id": str(NORTHWIND),
            "agent_id": str(AGENT),
            "agent_version": 3,
            "action": "agent.list",
            "scope": "general",
            "digest": DIGEST,
            "approval_id": None,
        }
    )
