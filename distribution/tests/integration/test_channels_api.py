from uuid import UUID, uuid4

import pytest

from tests.integration.fakes import Siblings
from tests.integration.helpers import (
    TOOLS,
    Approvals,
    Running,
    api,
    bearer,
    issue,
    mcp_client,
    raw_initialize,
    text_of,
)
from tests.tokens import TokenMinter

pytestmark = pytest.mark.integration

SCHEMA = {"type": "object", "properties": {"q": {"type": "string"}}, "required": ["q"]}
EVIDENCE = ("kind", "passed", "reason", "status_before", "status_after")


def channel_body(
    agent: UUID, kind: str = "claude", version: int = 1, **extra: object
) -> dict[str, object]:
    return {
        "type": kind,
        "agent_id": str(agent),
        "agent_version": version,
        "display_name": f"{kind} connector",
        **extra,
    }


async def test_setup_status_advances_only_with_evidence(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    agent = siblings.publish_version(tenant, SCHEMA)
    await approvals.decide(tenant, agent, 1)
    async with api(distribution, tokens.user(tenant)) as admin:
        created = await admin.post(
            "/channels",
            json=channel_body(agent, public_mcp_url="https://agents.example.com/mcp/v1"),
        )
        assert created.status_code == 201, created.text
        channel = created.json()
        assert (channel["setup_status"], channel["state"], channel["public_mcp_url"]) == (
            "configured",
            "active",
            "https://agents.example.com/mcp/v1",
        )
        path = f"/channels/{channel['id']}"

        early = await admin.post(
            f"{path}/publication", json={"reference_url": "https://claude.ai/synthetic"}
        )
        assert (early.status_code, early.json()["error"]["message"]) == (
            409,
            "Record publication only after an external connection test passed.",
        )
        external = await admin.post(f"{path}/tests", json={"target": "external"})
        assert (external.status_code, external.json()["error"]["code"]) == (
            412,
            "precondition_failed",
        )
        assert external.json()["error"]["message"].startswith("External calls are off.")

        local = await admin.post(f"{path}/tests", json={"target": "local"})
        assert local.status_code == 200, local.text
        evidence = local.json()["evidence"]
        assert local.json()["channel"]["setup_status"] == "locally_verified"
        assert {key: evidence[key] for key in EVIDENCE} == {
            "kind": "local_connection_test",
            "passed": True,
            "reason": None,
            "status_before": "configured",
            "status_after": "locally_verified",
        }
        assert {key: evidence["details"][key] for key in ("target", "endpoint_host", "tools")} == {
            "target": "local",
            "endpoint_host": "local",
            "tools": TOOLS,
        }
        assert evidence["details"]["agent_listed"] is True

        detail = (await admin.get(path)).json()
        assert [item["id"] for item in detail["evidence"]] == [evidence["id"]]
        assert (detail["profile"]["type"], detail["profile"]["guide"]) == (
            "claude",
            "docs/claude.md",
        )
        assert (await admin.get("/credentials")).json() == {"items": [], "next_cursor": None}


async def test_failed_connection_test_proves_nothing(
    distribution: Running, siblings: Siblings, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    unapproved = siblings.publish_version(tenant, SCHEMA)
    siblings.no_rule.add(tenant)
    async with api(distribution, tokens.user(tenant)) as admin:
        channel = (await admin.post("/channels", json=channel_body(unapproved, "mcp"))).json()
        siblings.no_rule.discard(tenant)
        tested = await admin.post(f"/channels/{channel['id']}/tests", json={"target": "local"})
        assert tested.status_code == 200
        assert {key: tested.json()["evidence"][key] for key in EVIDENCE} == {
            "kind": "local_connection_test",
            "passed": False,
            "reason": "agent_not_listed",
            "status_before": "configured",
            "status_after": "configured",
        }
        publish = await admin.post(
            f"/channels/{channel['id']}/publication",
            json={"reference_url": "https://example.com/listing"},
        )
        assert (publish.status_code, publish.json()["error"]["message"]) == (
            409,
            "Custom MCP clients have no store or directory to publish to.",
        )


async def test_disable_enable_and_revoke(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    agent = siblings.publish_version(tenant, SCHEMA)
    other = siblings.publish_version(tenant, SCHEMA)
    await approvals.decide(tenant, agent, 1)
    await approvals.decide(tenant, other, 1)
    async with api(distribution, tokens.user(tenant)) as admin:
        channel = (await admin.post("/channels", json=channel_body(agent, "copilot"))).json()
        path = f"/channels/{channel['id']}"
        assert (await admin.post(f"{path}/tests", json={})).json()["channel"]["setup_status"] == (
            "locally_verified"
        )
        bound = await issue(admin, channel_id=channel["id"])
        headers = bearer(bound["token"])

        async with mcp_client(distribution.mcp_url, headers) as client:
            listed = await client.call_tool("list_agents", {})
            assert [a["agent_id"] for a in listed.structured_content["agents"]] == [str(agent)]
            scoped = await client.call_tool(
                "invoke_agent", {"agent_id": str(other), "version": 1, "input": {"q": "x"}}
            )
            assert text_of(scoped) == (
                "credential_scope: This credential is limited to another agent version."
            )

        disabled = (await admin.post(f"{path}/disable")).json()
        assert (disabled["state"], disabled["state_reason"], disabled["setup_status"]) == (
            "disabled",
            "disabled_by_admin",
            "locally_verified",
        )
        refused = await raw_initialize(distribution.mcp_url, headers)
        assert (refused.status_code, refused.json()["error"]["message"]) == (
            403,
            "The channel for this credential is disabled.",
        )
        paused_test = await admin.post(f"{path}/tests", json={"target": "local"})
        assert (paused_test.status_code, paused_test.json()["error"]["code"]) == (409, "conflict")

        enabled = (await admin.post(f"{path}/enable")).json()
        assert (enabled["state"], enabled["state_reason"], enabled["setup_status"]) == (
            "active",
            None,
            "configured",
        )
        assert (await raw_initialize(distribution.mcp_url, headers)).status_code == 200

        revoked = (await admin.post(f"{path}/revoke")).json()
        assert (revoked["state"], revoked["state_reason"]) == ("revoked", "revoked_by_admin")
        credentials = (await admin.get("/credentials")).json()["items"]
        assert [(c["id"], c["status"]) for c in credentials] == [(bound["id"], "revoked")]
        assert (await raw_initialize(distribution.mcp_url, headers)).status_code == 401
        reenable = await admin.post(f"{path}/enable")
        assert (reenable.status_code, reenable.json()["error"]["message"]) == (
            409,
            "A revoked channel cannot change.",
        )
        late = await issue_status(admin, channel["id"])
        assert late == 409

        again = await admin.post("/channels", json=channel_body(agent, "copilot"))
        assert again.status_code == 201
        duplicate = await admin.post("/channels", json=channel_body(agent, "copilot"))
        assert (duplicate.status_code, duplicate.json()["error"]["code"]) == (409, "conflict")


async def issue_status(admin: object, channel_id: str) -> int:
    response = await admin.post("/credentials", json={"name": "late", "channel_id": channel_id})  # type: ignore[attr-defined]
    status: int = response.status_code
    return status


async def test_validation_roles_licensing_and_tenant_isolation(
    distribution: Running, siblings: Siblings, tokens: TokenMinter
) -> None:
    tenant, other_tenant = uuid4(), uuid4()
    siblings.no_rule.add(tenant)
    agent = siblings.publish_version(tenant, SCHEMA)
    for version in (2, 3):
        siblings.publish_version(tenant, SCHEMA, version=version, agent_id=agent)
    async with api(distribution, tokens.user(tenant)) as admin:
        insecure = await admin.post(
            "/channels", json=channel_body(agent, public_mcp_url="http://agents.example.com/mcp")
        )
        assert insecure.status_code == 422
        assert insecure.json()["error"]["details"] == [
            {"field": "public_mcp_url", "issue": "The public MCP URL must be an https:// URL."}
        ]
        unknown = await admin.post("/channels", json=channel_body(uuid4()))
        assert (unknown.status_code, unknown.json()["error"]["message"]) == (
            404,
            "Agent version not found.",
        )
        ids = []
        for version in (1, 2, 3):
            created = await admin.post("/channels", json=channel_body(agent, version=version))
            ids.append(created.json()["id"])
        first = (await admin.get("/channels", params={"limit": 2})).json()
        assert [item["id"] for item in first["items"]] == [ids[2], ids[1]]
        second = (
            await admin.get("/channels", params={"limit": 2, "cursor": first["next_cursor"]})
        ).json()
        assert ([item["id"] for item in second["items"]], second["next_cursor"]) == (
            [ids[0]],
            None,
        )
        patched = await admin.patch(
            f"/channels/{ids[0]}", json={"display_name": "Renamed", "public_mcp_url": None}
        )
        assert (patched.json()["display_name"], patched.json()["public_mcp_url"]) == (
            "Renamed",
            None,
        )
        types = (await admin.get("/channel-types")).json()
        assert [(t["type"], t["accepts_local_credential"]) for t in types] == [
            ("chatgpt", False),
            ("claude", True),
            ("copilot", True),
            ("mcp", True),
        ]
        endpoint = (await admin.get("/endpoint")).json()
        assert (endpoint["mcp_path"], endpoint["external_calls"], endpoint["tools"]) == (
            "/mcp/v1",
            False,
            ["list_agents", "invoke_agent", "get_run_status"],
        )

    async with api(distribution, tokens.user(tenant, "viewer")) as viewer:
        assert (await viewer.get("/channels")).status_code == 200
        denied = await viewer.post("/channels", json=channel_body(agent))
        assert (denied.status_code, denied.json()["error"]["code"]) == (403, "forbidden")
        assert (await viewer.get("/audit")).status_code == 403
        assert (await viewer.post("/credentials", json={"name": "x"})).status_code == 403

    async with api(distribution, None) as anonymous:
        assert (await anonymous.get("/channels")).status_code == 401

    async with api(distribution, tokens.user(other_tenant)) as stranger:
        for method, path in (
            ("GET", f"/channels/{ids[0]}"),
            ("PATCH", f"/channels/{ids[0]}"),
            ("POST", f"/channels/{ids[0]}/disable"),
            ("POST", f"/channels/{ids[0]}/tests"),
        ):
            response = await stranger.request(method, path, json={})
            assert (response.status_code, response.json()["error"]["code"]) == (404, "not_found")
        stolen = await stranger.get("/channels", params={"cursor": first["next_cursor"]})
        assert (stolen.status_code, stolen.json()["error"]["code"]) == (400, "bad_request")
        assert (await stranger.get("/channels")).json() == {"items": [], "next_cursor": None}

    siblings.unlicensed.add(other_tenant)
    async with api(distribution, tokens.user(other_tenant)) as unlicensed:
        response = await unlicensed.get("/channels")
        assert (response.status_code, response.json()["error"]["code"]) == (
            403,
            "module_not_licensed",
        )


async def test_health_reports_database_and_broker(distribution: Running) -> None:
    async with api(distribution, None) as client:
        live = await client.get(f"{distribution.url}/health/live")
        ready = await client.get(f"{distribution.url}/health/ready")
    assert (live.status_code, ready.status_code) == (200, 200)


async def test_configuring_an_unapproved_version_is_forbidden(
    distribution: Running, siblings: Siblings, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    agent = siblings.publish_version(tenant, SCHEMA)
    async with api(distribution, tokens.user(tenant)) as admin:
        denied = await admin.post("/channels", json=channel_body(agent, "mcp"))
        error = denied.json()["error"]
        assert (denied.status_code, error["code"], error["message"], error["details"]) == (
            403,
            "forbidden",
            "This agent version is not approved for distribution over MCP.",
            [{"field": "agent_version", "issue": "approval_missing"}],
        )
        assert (await admin.get("/channels")).json()["items"] == []
