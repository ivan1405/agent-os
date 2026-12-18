"""Workflow 5 and brief section 9 acceptance against PostgreSQL 17."""

from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_governance.adapters.tables import agent_versions, event_inbox
from agentos_governance.application.service import GovernanceService
from agentos_governance.client import ApprovalGate
from agentos_governance.domain.model import GovernedAction
from tests.conftest import (
    ADA,
    CONTOSO,
    GRACE,
    MAYA,
    NORTHWIND,
    FakePlatform,
    FakeRequirements,
)
from tests.integration.conftest import (
    AGENT,
    DIGEST_V1,
    DIGEST_V2,
    SUITE,
    evaluation_event,
    outbox,
    validate_event,
    version_event,
)

API = "/api/v1/governance"


async def make_policy(
    client: httpx.AsyncClient, platform: FakePlatform, **overrides: Any
) -> dict[str, Any]:
    body = {
        "name": "Distribution needs a reviewer and a passing evaluation",
        "action": "agent.distribute",
        "scope": "*",
        "require_passing_evaluation": True,
        "evaluation_suite_id": str(SUITE),
        **overrides,
    }
    response = await client.post(
        f"{API}/policies", json=body, headers=platform.user(ADA, NORTHWIND, "admin")
    )
    assert response.status_code == 201, response.text
    return dict(response.json())


async def request_approval(
    client: httpx.AsyncClient,
    platform: FakePlatform,
    version: int = 1,
    *,
    user: UUID = GRACE,
    role: str = "builder",
    headers: dict[str, str] | None = None,
    **overrides: Any,
) -> httpx.Response:
    body = {
        "agent_id": str(AGENT),
        "agent_version": version,
        "action": "agent.distribute",
        "scope": "general",
        "justification": "Ship to the MCP channel",
        **overrides,
    }
    return await client.post(
        f"{API}/approvals",
        json=body,
        headers={**platform.user(user, NORTHWIND, role), **(headers or {})},
    )


async def decide(
    client: httpx.AsyncClient,
    platform: FakePlatform,
    approval_id: str,
    decision: str = "approved",
    *,
    user: UUID = ADA,
    tenant: UUID = NORTHWIND,
) -> httpx.Response:
    return await client.post(
        f"{API}/approvals/{approval_id}/decision",
        json={"decision": decision, "note": "Reviewed"},
        headers=platform.user(user, tenant, "admin"),
    )


async def check(
    client: httpx.AsyncClient,
    platform: FakePlatform,
    version: int,
    *,
    tenant: UUID = NORTHWIND,
    **extra: Any,
) -> dict[str, Any]:
    response = await client.post(
        "/internal/v1/decisions",
        json={
            "tenant_id": str(tenant),
            "agent_id": str(AGENT),
            "agent_version": version,
            "action": "agent.distribute",
            "scope": "mcp",
            **extra,
        },
        headers=platform.service("distribution"),
    )
    assert response.status_code == 200, response.text
    body = dict(response.json())
    return {k: body[k] for k in ("allowed", "required", "reason", "approval_id")}


def error(response: httpx.Response) -> tuple[int, str, list[dict[str, str]]]:
    body = response.json()["error"]
    return response.status_code, body["code"], body.get("details", [])


async def test_failing_evaluation_blocks_approval_per_policy(
    client: httpx.AsyncClient,
    platform: FakePlatform,
    service: GovernanceService,
    engine: AsyncEngine,
) -> None:
    policy = await make_policy(client, platform)
    await service.on_version_published(version_event(1, DIGEST_V1))
    await service.on_evaluation_completed(evaluation_event(1, "passed", 1))
    failing = evaluation_event(1, "failed", 2)
    await service.on_evaluation_completed(failing)
    approval = (await request_approval(client, platform)).json()
    assert approval["status"] == "pending"

    blocked = await decide(client, platform, approval["id"])
    assert error(blocked) == (
        412,
        "precondition_failed",
        [{"field": "evaluation", "issue": "evaluation_failed"}],
    )
    still = await client.get(
        f"{API}/approvals/{approval['id']}", headers=platform.user(GRACE, NORTHWIND, "builder")
    )
    assert still.json()["status"] == "pending"
    assert await outbox(engine) == []

    passing = evaluation_event(1, "passed", 3)
    await service.on_evaluation_completed(passing)
    approved = await decide(client, platform, approval["id"])
    body = approved.json()
    assert approved.status_code == 200
    assert (body["status"], body["decided_by"], body["digest"]) == ("approved", str(ADA), DIGEST_V1)
    assert (body["policy_id"], body["policy_revision"]) == (policy["id"], 1)
    assert body["evaluation"]["evaluation_id"] == str(passing.data["evaluation_id"])

    events = await outbox(engine)
    assert len(events) == 1
    validate_event(events[0])
    assert (events[0]["type"], events[0]["producer"], events[0]["tenant_id"]) == (
        "approval.decided",
        "governance",
        str(NORTHWIND),
    )
    assert events[0]["data"] == {
        "approval_id": approval["id"],
        "agent_id": str(AGENT),
        "agent_version": 1,
        "decision": "approved",
        "scope": "general",
        "decided_by": str(ADA),
        "action": "agent.distribute",
        "digest": DIGEST_V1,
    }

    audit = await client.get(
        f"{API}/audit",
        params={"resource_id": approval["id"]},
        headers=platform.user(ADA, NORTHWIND, "admin"),
    )
    trail = [(e["action"], e["actor"], e["details"].get("reason")) for e in audit.json()["items"]]
    assert trail == [
        ("approval.approved", str(ADA), None),
        ("approval.blocked", str(ADA), "evaluation_failed"),
        ("approval.requested", str(GRACE), None),
    ]
    assert "Ship to the MCP channel" not in audit.text


async def test_missing_evaluation_blocks_approval(
    client: httpx.AsyncClient, platform: FakePlatform, service: GovernanceService
) -> None:
    await make_policy(client, platform)
    await service.on_version_published(version_event(1, DIGEST_V1))
    approval = (await request_approval(client, platform)).json()
    assert error(await decide(client, platform, approval["id"])) == (
        412,
        "precondition_failed",
        [{"field": "evaluation", "issue": "evaluation_missing"}],
    )


async def test_self_review_is_rejected(
    client: httpx.AsyncClient,
    platform: FakePlatform,
    service: GovernanceService,
    engine: AsyncEngine,
) -> None:
    await service.on_version_published(version_event(1, DIGEST_V1))
    own = (await request_approval(client, platform, user=ADA, role="admin")).json()
    response = await decide(client, platform, own["id"], user=ADA)
    assert error(response) == (403, "forbidden", [])
    assert response.json()["error"]["message"] == (
        "Reviewers cannot decide their own approval requests."
    )
    current = await client.get(
        f"{API}/approvals/{own['id']}", headers=platform.user(ADA, NORTHWIND, "admin")
    )
    assert current.json()["status"] == "pending"
    assert await outbox(engine) == []


async def test_v1_approval_is_not_reused_for_v2_and_v2_needs_its_own_decision(
    client: httpx.AsyncClient, platform: FakePlatform, service: GovernanceService
) -> None:
    await service.on_version_published(version_event(1, DIGEST_V1))
    v1 = (await request_approval(client, platform, 1, digest=DIGEST_V1)).json()
    assert (await decide(client, platform, v1["id"])).status_code == 200
    assert await check(client, platform, 1, digest=DIGEST_V1) == {
        "allowed": True,
        "required": True,
        "reason": "approved",
        "approval_id": v1["id"],
    }

    await service.on_version_published(version_event(2, DIGEST_V2))
    reused = await check(client, platform, 2, approval_id=v1["id"])
    assert (reused["allowed"], reused["reason"]) == (False, "approval_not_for_version")
    assert (await check(client, platform, 2))["reason"] == "approval_missing"
    assert (await check(client, platform, 1, digest=DIGEST_V2))["reason"] == "digest_mismatch"

    v2 = (await request_approval(client, platform, 2)).json()
    assert (await check(client, platform, 2))["reason"] == "approval_pending"
    approved = await decide(client, platform, v2["id"])
    assert approved.json()["digest"] == DIGEST_V2
    assert await check(client, platform, 2) == {
        "allowed": True,
        "required": True,
        "reason": "approved",
        "approval_id": v2["id"],
    }


async def test_request_digest_must_match_the_published_version(
    client: httpx.AsyncClient, platform: FakePlatform, service: GovernanceService
) -> None:
    await service.on_version_published(version_event(1, DIGEST_V1))
    response = await request_approval(client, platform, 1, digest=DIGEST_V2)
    assert error(response) == (
        422,
        "validation_failed",
        [{"field": "digest", "issue": "does not match the published version"}],
    )


async def test_unpublished_version_cannot_be_approved(
    client: httpx.AsyncClient, platform: FakePlatform
) -> None:
    approval = (await request_approval(client, platform, 3)).json()
    assert error(await decide(client, platform, approval["id"])) == (
        412,
        "precondition_failed",
        [{"field": "agent_version", "issue": "version_not_published"}],
    )


async def test_other_tenants_ids_return_404(
    client: httpx.AsyncClient,
    platform: FakePlatform,
    service: GovernanceService,
    requirements: FakeRequirements,
) -> None:
    policy = await make_policy(client, platform)
    await service.on_version_published(version_event(1, DIGEST_V1))
    approval = (await request_approval(client, platform)).json()
    maya = platform.user(MAYA, CONTOSO, "admin")
    attempts = [
        await client.get(f"{API}/approvals/{approval['id']}", headers=maya),
        await decide(client, platform, approval["id"], user=MAYA, tenant=CONTOSO),
        await client.get(f"{API}/policies/{policy['id']}", headers=maya),
        await client.put(
            f"{API}/policies/{policy['id']}",
            json={"name": "x", "require_passing_evaluation": False, "enabled": False},
            headers=maya,
        ),
    ]
    assert [error(r)[:2] for r in attempts] == [(404, "not_found")] * 4
    listing = await client.get(f"{API}/approvals", headers=maya)
    audit = await client.get(f"{API}/audit", headers=maya)
    assert (listing.json(), audit.json()) == (
        {"items": [], "next_cursor": None},
        {"items": [], "next_cursor": None},
    )
    requirements.required[CONTOSO] = frozenset({GovernedAction.DISTRIBUTE})
    foreign = await check(client, platform, 1, tenant=CONTOSO, approval_id=approval["id"])
    assert (foreign["allowed"], foreign["reason"]) == (False, "approval_not_for_version")


async def test_rejection_and_revocation_are_published_and_deny(
    client: httpx.AsyncClient,
    platform: FakePlatform,
    service: GovernanceService,
    engine: AsyncEngine,
) -> None:
    await service.on_version_published(version_event(1, DIGEST_V1))
    first = (await request_approval(client, platform)).json()
    rejected = await decide(client, platform, first["id"], "rejected")
    assert rejected.json()["status"] == "rejected"
    assert (await check(client, platform, 1))["reason"] == "approval_rejected"
    again = await decide(client, platform, first["id"])
    assert error(again)[:2] == (409, "conflict")

    second = (await request_approval(client, platform)).json()
    await decide(client, platform, second["id"])
    revoked = await client.post(
        f"{API}/approvals/{second['id']}/revocation",
        json={"note": "Superseded"},
        headers=platform.user(ADA, NORTHWIND, "admin"),
    )
    assert revoked.json()["status"] == "revoked"
    assert await check(client, platform, 1) == {
        "allowed": False,
        "required": True,
        "reason": "approval_revoked",
        "approval_id": second["id"],
    }
    events = await outbox(engine)
    for event in events:
        validate_event(event)
    assert [(e["data"]["approval_id"], e["data"]["decision"]) for e in events] == [
        (first["id"], "rejected"),
        (second["id"], "approved"),
        (second["id"], "revoked"),
    ]


async def test_open_requests_are_unique_and_idempotency_keys_replay(
    client: httpx.AsyncClient, platform: FakePlatform
) -> None:
    key = {"Idempotency-Key": "approval-request-0001"}
    first = await request_approval(client, platform, headers=key)
    replay = await request_approval(client, platform, headers=key)
    assert (first.status_code, replay.status_code) == (201, 201)
    assert replay.json()["id"] == first.json()["id"]
    changed = await request_approval(client, platform, headers=key, scope="mcp")
    duplicate = await request_approval(client, platform)
    assert [error(r)[:2] for r in (changed, duplicate)] == [(409, "conflict")] * 2


async def test_policies_are_paged_unique_and_revised(
    client: httpx.AsyncClient, platform: FakePlatform
) -> None:
    for scope in ("*", "mcp", "chatgpt"):
        await make_policy(client, platform, scope=scope, name=f"Distribute {scope}")
    duplicate = await client.post(
        f"{API}/policies",
        json={"name": "again", "action": "agent.distribute", "scope": "mcp"},
        headers=platform.user(ADA, NORTHWIND, "admin"),
    )
    assert error(duplicate)[:2] == (409, "conflict")

    viewer = platform.user(MAYA, CONTOSO, "admin")
    alan = platform.user(UUID("a1000000-0000-4000-8000-000000000003"), NORTHWIND, "viewer")
    page1 = (await client.get(f"{API}/policies", params={"limit": 2}, headers=alan)).json()
    assert [p["scope"] for p in page1["items"]] == ["*", "mcp"]
    page2 = await client.get(
        f"{API}/policies", params={"limit": 2, "cursor": page1["next_cursor"]}, headers=alan
    )
    assert ([p["scope"] for p in page2.json()["items"]], page2.json()["next_cursor"]) == (
        ["chatgpt"],
        None,
    )
    stolen = await client.get(
        f"{API}/policies", params={"cursor": page1["next_cursor"]}, headers=viewer
    )
    assert error(stolen)[:2] == (400, "bad_request")

    target = page1["items"][1]["id"]
    updated = await client.put(
        f"{API}/policies/{target}",
        json={
            "name": "MCP needs review only",
            "require_passing_evaluation": False,
            "enabled": True,
        },
        headers=platform.user(ADA, NORTHWIND, "admin"),
    )
    assert (updated.json()["revision"], updated.json()["require_passing_evaluation"]) == (2, False)
    audit = await client.get(
        f"{API}/audit",
        params={"resource_id": target},
        headers=platform.user(ADA, NORTHWIND, "admin"),
    )
    assert [(e["action"], e["details"]["revision"]) for e in audit.json()["items"]] == [
        ("policy.updated", 2),
        ("policy.created", 1),
    ]


async def test_redelivered_events_are_processed_once(
    service: GovernanceService, engine: AsyncEngine
) -> None:
    event = version_event(1, DIGEST_V1)
    await service.on_version_published(event)
    await service.on_version_published(event)
    await service.on_version_published(version_event(1, DIGEST_V2))
    async with engine.connect() as conn:
        versions = (await conn.execute(select(agent_versions.c.digest))).scalars().all()
        claimed = await conn.scalar(select(func.count()).select_from(event_inbox))
    assert (versions, claimed) == ([DIGEST_V1], 2)


async def test_gate_denies_on_outage_only_for_tenants_that_require_approval(
    client: httpx.AsyncClient,
    platform: FakePlatform,
    service: GovernanceService,
    requirements: FakeRequirements,
) -> None:
    class Tokens:
        async def headers(self) -> dict[str, str]:
            return platform.service("distribution")

    await service.on_version_published(version_event(1, DIGEST_V1))
    approval = (await request_approval(client, platform)).json()
    await decide(client, platform, approval["id"])

    live = ApprovalGate(requirements, "http://governance", Tokens(), client)
    unreachable = ApprovalGate(
        requirements, "http://127.0.0.1:9", Tokens(), httpx.AsyncClient(), timeout=0.5
    )

    async def outcome(gate: ApprovalGate, tenant: UUID) -> tuple[bool, int, str]:
        result = await gate.check(
            tenant_id=tenant,
            agent_id=AGENT,
            agent_version=1,
            action=GovernedAction.DISTRIBUTE,
            scope="mcp",
        )
        return result.allowed, result.status, result.reason

    assert await outcome(live, NORTHWIND) == (True, 200, "approved")
    assert await outcome(unreachable, NORTHWIND) == (False, 503, "governance_unavailable")
    assert await outcome(unreachable, CONTOSO) == (True, 200, "not_required")
