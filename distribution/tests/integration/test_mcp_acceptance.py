"""Workflow 5 (MCP part): the official SDK client over Streamable HTTP against the running service."""

from uuid import UUID, uuid4

import pytest

from tests.integration.fakes import Siblings
from tests.integration.helpers import (
    TOOLS,
    Approvals,
    Running,
    api,
    bearer,
    expose,
    issue,
    mcp_client,
    raw_initialize,
    refused,
    text_of,
)
from tests.tokens import TokenMinter

pytestmark = pytest.mark.integration

SCHEMA = {
    "type": "object",
    "properties": {"question": {"type": "string", "maxLength": 200}},
    "required": ["question"],
    "additionalProperties": False,
}
RUN_FIELDS = (
    "agent_id",
    "version",
    "status",
    "output",
    "output_truncated",
    "output_bytes",
    "output_preview",
    "error_code",
)


async def test_sdk_client_lists_tools_and_invokes_an_approved_version(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant, admin_id = uuid4(), uuid4()
    agent = siblings.publish_version(tenant, SCHEMA, name="Invoice triage")
    await approvals.decide(tenant, agent, 1)
    async with api(distribution, tokens.user(tenant, user_id=admin_id)) as admin:
        credential = await issue(admin)
        await expose(admin, agent)

    async with mcp_client(distribution.mcp_url, bearer(credential["token"])) as client:
        listing = await client.list_tools()
        assert sorted(tool.name for tool in listing.tools) == TOOLS
        agents = await client.call_tool("list_agents", {})
        assert agents.is_error is False
        assert agents.structured_content == {
            "agents": [
                {
                    "agent_id": str(agent),
                    "version": 1,
                    "name": "Invoice triage",
                    "description": "Synthetic test agent",
                    "input_schema": SCHEMA,
                    "input_schema_omitted": False,
                }
            ]
        }
        invoked = await client.call_tool(
            "invoke_agent",
            {"agent_id": str(agent), "version": 1, "input": {"question": "Which are overdue?"}},
        )
        assert invoked.is_error is False, text_of(invoked)
        run = invoked.structured_content
        assert run is not None
        assert {key: run[key] for key in RUN_FIELDS} == {
            "agent_id": str(agent),
            "version": 1,
            "status": "succeeded",
            "output": {"text": "handled 1 fields"},
            "output_truncated": False,
            "output_bytes": 27,
            "output_preview": None,
            "error_code": None,
        }
        status = await client.call_tool("get_run_status", {"run_id": run["run_id"]})
        assert status.structured_content == run

    [request] = siblings.requests_for(tenant)
    UUID(request.pop("idempotency_key"))
    on_behalf_of = {"user_id": str(admin_id), "role": "admin"}
    assert request == {
        "caller": "service:distribution",
        "tenant_id": str(tenant),
        "on_behalf_of": on_behalf_of,
        "agent_id": str(agent),
        "agent_version": 1,
        "input": {"question": "Which are overdue?"},
    }
    assert siblings.checks_for(tenant) == [
        {
            "caller": "service:distribution",
            "tenant_id": str(tenant),
            "principal": on_behalf_of,
            "action": "launch",
            "agent_id": str(agent),
            "version": 1,
        }
    ]


async def test_x_api_key_header_and_user_sessions_are_accepted(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    agent = siblings.publish_version(tenant, SCHEMA)
    await approvals.decide(tenant, agent, 1)
    async with api(distribution, tokens.user(tenant)) as admin:
        credential = await issue(admin)
        await expose(admin, agent)
    for headers in ({"X-API-Key": credential["token"]}, bearer(tokens.user(tenant, "viewer"))):
        async with mcp_client(distribution.mcp_url, headers) as client:
            listed = await client.call_tool("list_agents", {})
        assert [item["agent_id"] for item in listed.structured_content["agents"]] == [str(agent)]


async def test_revoked_credential_is_denied(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    agent = siblings.publish_version(tenant, SCHEMA)
    await approvals.decide(tenant, agent, 1)
    async with api(distribution, tokens.user(tenant)) as admin:
        credential = await issue(admin)
        assert await refused(distribution.mcp_url, bearer(credential["token"])) == set()

        revoked = await admin.post(f"/credentials/{credential['id']}/revoke")
        assert (revoked.status_code, revoked.json()["status"]) == (200, "revoked")

        assert await refused(distribution.mcp_url, bearer(credential["token"])) == {401}
        raw = await raw_initialize(distribution.mcp_url, bearer(credential["token"]))
        assert raw.status_code == 401
        assert raw.headers["www-authenticate"] == 'Bearer realm="agentos-mcp"'
        assert (raw.json()["error"]["code"], raw.json()["error"]["message"]) == (
            "unauthenticated",
            "The MCP credential has been revoked.",
        )
        trail = (await admin.get("/audit", params={"action": "mcp.authenticate"})).json()
    latest = trail["items"][0]
    assert {key: latest[key] for key in ("outcome", "reason", "credential_id", "actor_type")} == {
        "outcome": "denied",
        "reason": "credential_revoked",
        "credential_id": credential["id"],
        "actor_type": "credential",
    }


async def test_missing_unknown_and_unlicensed_credentials_are_denied(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    missing = await raw_initialize(distribution.mcp_url, {})
    assert (missing.status_code, missing.json()["error"]["code"]) == (401, "unauthenticated")
    unknown = await raw_initialize(distribution.mcp_url, bearer("aosmcp_" + "A" * 43))
    assert (unknown.status_code, unknown.json()["error"]["message"]) == (
        401,
        "The MCP credential is not valid.",
    )
    tenant = uuid4()
    async with api(distribution, tokens.user(tenant)) as admin:
        credential = await issue(admin)
    siblings.unlicensed.add(tenant)
    unlicensed = await raw_initialize(distribution.mcp_url, bearer(credential["token"]))
    assert (unlicensed.status_code, unlicensed.json()["error"]["code"]) == (
        403,
        "module_not_licensed",
    )


async def test_unapproved_and_unpublished_versions_are_hidden_and_denied(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    approved = siblings.publish_version(tenant, SCHEMA, name="Approved")
    pending = siblings.publish_version(tenant, SCHEMA, name="Pending")
    draft = siblings.publish_version(tenant, SCHEMA, name="Draft")
    await approvals.decide(tenant, approved, 1)
    await approvals.decide(tenant, draft, 1)
    siblings.no_rule.add(tenant)
    async with api(distribution, tokens.user(tenant)) as admin:
        credential = await issue(admin)
        for agent in (approved, pending, draft):
            await expose(admin, agent)
    # The tenant turned the approval rule on and the draft was withdrawn after exposure.
    siblings.no_rule.discard(tenant)
    siblings.versions[(tenant, draft, 1)].update(
        status="withdrawn", withdrawn_at="2026-12-18T20:00:00Z"
    )

    async with mcp_client(distribution.mcp_url, bearer(credential["token"])) as client:
        listed = await client.call_tool("list_agents", {})
        assert [item["name"] for item in listed.structured_content["agents"]] == ["Approved"]
        for agent, expected in (
            (pending, "approval_missing: "),
            (draft, "version_not_published: "),
        ):
            result = await client.call_tool(
                "invoke_agent", {"agent_id": str(agent), "version": 1, "input": {"question": "q"}}
            )
            assert result.is_error is True
            assert text_of(result).startswith(expected)
    assert siblings.requests_for(tenant) == []


async def test_invocation_rechecks_approval_instead_of_trusting_discovery(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    agent = siblings.publish_version(tenant, SCHEMA)
    await approvals.decide(tenant, agent, 1)
    async with api(distribution, tokens.user(tenant)) as admin:
        credential = await issue(admin)
        await expose(admin, agent)
    arguments = {"agent_id": str(agent), "version": 1, "input": {"question": "q"}}
    async with mcp_client(distribution.mcp_url, bearer(credential["token"])) as client:
        before = await client.call_tool("list_agents", {})
        assert len(before.structured_content["agents"]) == 1
        siblings.decisions[(tenant, agent, 1, "mcp")] = "revoked"
        after = await client.call_tool("list_agents", {})
        assert after.structured_content == {"agents": []}
        denied = await client.call_tool("invoke_agent", arguments)
        assert text_of(denied) == (
            "approval_revoked: This agent version is not approved for distribution over MCP."
        )
    assert siblings.requests_for(tenant) == []


async def test_other_tenants_agents_runs_and_resources_are_invisible(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant_a, tenant_b = uuid4(), uuid4()
    agent_a = siblings.publish_version(tenant_a, SCHEMA, name="Tenant A agent")
    agent_b = siblings.publish_version(tenant_b, SCHEMA, name="Tenant B agent")
    await approvals.decide(tenant_a, agent_a, 1)
    await approvals.decide(tenant_b, agent_b, 1)
    async with api(distribution, tokens.user(tenant_a)) as admin_a:
        credential_a = await issue(admin_a)
        channel_a = await admin_a.post(
            "/channels",
            json={
                "type": "mcp",
                "agent_id": str(agent_a),
                "agent_version": 1,
                "display_name": "A",
            },
        )
        assert channel_a.status_code == 201
    async with api(distribution, tokens.user(tenant_b)) as admin_b:
        credential_b = await issue(admin_b)
        await expose(admin_b, agent_b)

    async with mcp_client(distribution.mcp_url, bearer(credential_a["token"])) as client:
        run_a = await client.call_tool(
            "invoke_agent", {"agent_id": str(agent_a), "version": 1, "input": {"question": "q"}}
        )
        assert run_a.is_error is False
    async with mcp_client(distribution.mcp_url, bearer(credential_b["token"])) as client:
        listed = await client.call_tool("list_agents", {})
        assert [item["name"] for item in listed.structured_content["agents"]] == ["Tenant B agent"]
        foreign = await client.call_tool(
            "invoke_agent", {"agent_id": str(agent_a), "version": 1, "input": {"question": "q"}}
        )
        assert text_of(foreign) == "agent_version_not_found: Agent version not found."
        status = await client.call_tool(
            "get_run_status", {"run_id": run_a.structured_content["run_id"]}
        )
        assert text_of(status) == "run_not_found: Run not found."

    async with api(distribution, tokens.user(tenant_b)) as admin_b:
        channel_id = channel_a.json()["id"]
        assert (await admin_b.get(f"/channels/{channel_id}")).status_code == 404
        assert (await admin_b.post(f"/channels/{channel_id}/revoke")).status_code == 404
        assert (await admin_b.post(f"/credentials/{credential_a['id']}/revoke")).status_code == 404
        trail = (await admin_b.get("/audit")).json()["items"]
    mentions = [item for item in trail if item["agent_id"] == str(agent_a)]
    assert [(m["action"], m["outcome"], m["reason"], m["run_id"]) for m in mentions] == [
        ("mcp.invoke_agent", "denied", "agent_version_not_found", None)
    ]
    assert credential_a["id"] not in {item["credential_id"] for item in trail}
    assert len(siblings.requests_for(tenant_b)) == 0
    assert await refused(distribution.mcp_url, bearer(credential_a["token"])) == set()


async def test_arguments_are_validated_against_the_exact_version_schema(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    agent = siblings.publish_version(tenant, SCHEMA)
    siblings.publish_version(
        tenant,
        {
            "type": "object",
            "properties": {"ticket_id": {"type": "integer"}},
            "required": ["ticket_id"],
            "additionalProperties": False,
        },
        version=2,
        agent_id=agent,
    )
    await approvals.decide(tenant, agent, 1)
    await approvals.decide(tenant, agent, 2)
    async with api(distribution, tokens.user(tenant)) as admin:
        credential = await issue(admin)
        await expose(admin, agent, 1)
        await expose(admin, agent, 2)
    arguments = {"question": "synthetic-secret-marker"}
    async with mcp_client(distribution.mcp_url, bearer(credential["token"])) as client:
        rejected = await client.call_tool(
            "invoke_agent", {"agent_id": str(agent), "version": 2, "input": arguments}
        )
        assert rejected.is_error is True
        assert text_of(rejected) == (
            "input_invalid: The input does not match the agent version's input schema. "
            "(input.ticket_id is required; input violates 'additionalProperties')"
        )
        bad_id = await client.call_tool(
            "invoke_agent", {"agent_id": "not-a-uuid", "version": 1, "input": arguments}
        )
        assert (
            text_of(bad_id)
            == "agent_id_invalid: agent_id must be a UUID. (agent_id must be a UUID)"
        )
        accepted = await client.call_tool(
            "invoke_agent", {"agent_id": str(agent), "version": 1, "input": arguments}
        )
        assert accepted.is_error is False
    assert [item["agent_version"] for item in siblings.requests_for(tenant)] == [1]


async def test_large_outputs_are_bounded(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    agent = siblings.publish_version(tenant, SCHEMA)
    siblings.outputs[(tenant, agent, 1)] = {"text": "x" * 5000}
    await approvals.decide(tenant, agent, 1)
    async with api(distribution, tokens.user(tenant)) as admin:
        credential = await issue(admin)
        await expose(admin, agent)
    async with mcp_client(distribution.mcp_url, bearer(credential["token"])) as client:
        result = await client.call_tool(
            "invoke_agent", {"agent_id": str(agent), "version": 1, "input": {"question": "q"}}
        )
    run = result.structured_content
    assert (run["output"], run["output_truncated"], run["output_bytes"]) == (None, True, 5011)
    assert run["output_preview"] == '{"text":"' + "x" * 2039


async def test_audit_trail_holds_safe_metadata_only(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    agent = siblings.publish_version(tenant, SCHEMA)
    siblings.outputs[(tenant, agent, 1)] = {"text": "synthetic-output-marker"}
    await approvals.decide(tenant, agent, 1)
    async with api(distribution, tokens.user(tenant)) as admin:
        await expose(admin, agent)
        credential = await issue(admin)
        async with mcp_client(distribution.mcp_url, bearer(credential["token"])) as client:
            await client.call_tool("list_agents", {})
            ok = await client.call_tool(
                "invoke_agent",
                {
                    "agent_id": str(agent),
                    "version": 1,
                    "input": {"question": "synthetic-prompt-marker"},
                },
            )
            await client.call_tool(
                "invoke_agent",
                {
                    "agent_id": str(agent),
                    "version": 1,
                    "input": {"question": "synthetic-prompt-marker", "extra": 1},
                },
            )
        response = await admin.get("/audit", params={"limit": 10})
    assert response.status_code == 200
    for forbidden in ("synthetic-prompt-marker", "synthetic-output-marker", credential["token"]):
        assert forbidden not in response.text
    items = response.json()["items"]
    fields = ("action", "outcome", "reason", "actor_type", "actor_id", "agent_version")
    assert [tuple(item[key] for key in fields) for item in items[:4]] == [
        ("mcp.invoke_agent", "denied", "input_invalid", "credential", credential["id"], 1),
        ("mcp.invoke_agent", "allowed", None, "credential", credential["id"], 1),
        ("mcp.list_agents", "allowed", None, "credential", credential["id"], None),
        ("credential.issued", "allowed", None, "user", items[3]["actor_id"], None),
    ]
    denied, allowed, listed = items[0], items[1], items[2]
    assert (denied["input_bytes"], denied["output_bytes"], denied["run_id"]) == (48, None, None)
    assert (allowed["input_bytes"], allowed["output_bytes"], allowed["run_id"]) == (
        38,
        34,
        ok.structured_content["run_id"],
    )
    assert (allowed["agent_id"], allowed["credential_id"]) == (str(agent), credential["id"])
    assert listed["result_count"] == 1


async def test_only_versions_with_an_active_channel_are_exposed(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    agent = siblings.publish_version(tenant, SCHEMA, name="Exposed later")
    await approvals.decide(tenant, agent, 1)
    arguments = {"agent_id": str(agent), "version": 1, "input": {"question": "q"}}
    hidden = "agent_version_not_found: Agent version not found."
    async with api(distribution, tokens.user(tenant)) as admin:
        headers = bearer((await issue(admin))["token"])
        async with mcp_client(distribution.mcp_url, headers) as client:
            assert (await client.call_tool("list_agents", {})).structured_content == {"agents": []}
            assert text_of(await client.call_tool("invoke_agent", arguments)) == hidden

        channel = await expose(admin, agent)
        async with mcp_client(distribution.mcp_url, headers) as client:
            listed = await client.call_tool("list_agents", {})
        assert [a["name"] for a in listed.structured_content["agents"]] == ["Exposed later"]

        assert (await admin.post(f"/channels/{channel['id']}/disable")).status_code == 200
        async with mcp_client(distribution.mcp_url, headers) as client:
            assert (await client.call_tool("list_agents", {})).structured_content == {"agents": []}
            assert text_of(await client.call_tool("invoke_agent", arguments)) == hidden
    assert siblings.requests_for(tenant) == []


async def test_governance_is_asked_about_the_exact_version_digest_and_mcp_scope(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    agent = siblings.publish_version(tenant, SCHEMA)
    await approvals.decide(tenant, agent, 1)
    async with api(distribution, tokens.user(tenant)) as admin:
        await expose(admin, agent)
        credential = await issue(admin)
    async with mcp_client(distribution.mcp_url, bearer(credential["token"])) as client:
        invoked = await client.call_tool(
            "invoke_agent", {"agent_id": str(agent), "version": 1, "input": {"question": "q"}}
        )
    assert invoked.is_error is False, text_of(invoked)
    assert siblings.decisions_for(tenant)[-1] == {
        "caller": "service:distribution",
        "tenant_id": str(tenant),
        "agent_id": str(agent),
        "agent_version": 1,
        "action": "agent.distribute",
        "scope": "mcp",
        "digest": siblings.versions[(tenant, agent, 1)]["digest"],
    }


async def test_tenants_without_the_rule_keep_the_ordinary_flow(
    distribution: Running, siblings: Siblings, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    siblings.no_rule.add(tenant)
    siblings.governance_down.add(tenant)
    agent = siblings.publish_version(tenant, SCHEMA, name="Ordinary")
    async with api(distribution, tokens.user(tenant)) as admin:
        await expose(admin, agent)
        credential = await issue(admin)
    async with mcp_client(distribution.mcp_url, bearer(credential["token"])) as client:
        listed = await client.call_tool("list_agents", {})
        invoked = await client.call_tool(
            "invoke_agent", {"agent_id": str(agent), "version": 1, "input": {"question": "q"}}
        )
    assert [a["name"] for a in listed.structured_content["agents"]] == ["Ordinary"]
    assert invoked.is_error is False, text_of(invoked)
    assert siblings.decisions_for(tenant) == []
    assert len(siblings.requests_for(tenant)) == 1


async def test_core_or_governance_outages_deny_tenants_with_the_rule(
    distribution: Running, siblings: Siblings, tokens: TokenMinter
) -> None:
    outages = (
        (uuid4(), "governance", siblings.governance_down),
        (uuid4(), "identity", siblings.core_down),
    )
    for tenant, dependency, down in outages:
        agent = siblings.publish_version(tenant, SCHEMA)
        siblings.decisions[(tenant, agent, 1, "mcp")] = "approved"
        async with api(distribution, tokens.user(tenant)) as admin:
            await expose(admin, agent)
            credential = await issue(admin)
        down.add(tenant)
        async with mcp_client(distribution.mcp_url, bearer(credential["token"])) as client:
            listed = await client.call_tool("list_agents", {})
            invoked = await client.call_tool(
                "invoke_agent", {"agent_id": str(agent), "version": 1, "input": {"question": "q"}}
            )
        expected = (
            f"{dependency}_unavailable: The {dependency} service is unavailable; "
            "the request was denied."
        )
        assert (listed.is_error, text_of(listed)) == (True, expected)
        assert (invoked.is_error, text_of(invoked)) == (True, expected)
        assert siblings.requests_for(tenant) == []


async def test_user_sessions_run_as_the_user_and_registry_decides_launch(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant, builder = uuid4(), uuid4()
    agent = siblings.publish_version(tenant, SCHEMA)
    await approvals.decide(tenant, agent, 1)
    async with api(distribution, tokens.user(tenant)) as admin:
        await expose(admin, agent)
    arguments = {"agent_id": str(agent), "version": 1, "input": {"question": "q"}}
    session = bearer(tokens.user(tenant, "builder", user_id=builder))
    async with mcp_client(distribution.mcp_url, session) as client:
        allowed = await client.call_tool("invoke_agent", arguments)
        siblings.launch_denials[(tenant, agent)] = "role_insufficient"
        denied = await client.call_tool("invoke_agent", arguments)
        siblings.launch_denials[(tenant, agent)] = "not_visible"
        hidden = await client.call_tool("invoke_agent", arguments)
    assert allowed.is_error is False, text_of(allowed)
    assert (denied.is_error, text_of(denied)) == (
        True,
        "role_insufficient: You cannot launch this agent version.",
    )
    assert (hidden.is_error, text_of(hidden)) == (
        True,
        "agent_version_not_found: Agent version not found.",
    )
    principal = {"user_id": str(builder), "role": "builder"}
    assert [check["principal"] for check in siblings.checks_for(tenant)] == [principal] * 3
    assert [request["on_behalf_of"] for request in siblings.requests_for(tenant)] == [principal]


async def test_invoke_waits_for_queued_runs_and_status_reports_later_progress(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    agent = siblings.publish_version(tenant, SCHEMA)
    await approvals.decide(tenant, agent, 1)
    siblings.pending.add((tenant, agent))
    async with api(distribution, tokens.user(tenant)) as admin:
        credential = await issue(admin)
        await expose(admin, agent)
    async with mcp_client(distribution.mcp_url, bearer(credential["token"])) as client:
        started = await client.call_tool(
            "invoke_agent", {"agent_id": str(agent), "version": 1, "input": {"question": "q"}}
        )
        run = started.structured_content
        assert (run["status"], run["output"]) == ("running", None)
        siblings.pending.discard((tenant, agent))
        status = await client.call_tool("get_run_status", {"run_id": run["run_id"]})
    finished = status.structured_content
    assert (finished["run_id"], finished["status"], finished["output"]) == (
        run["run_id"],
        "succeeded",
        {"text": "handled 1 fields"},
    )
