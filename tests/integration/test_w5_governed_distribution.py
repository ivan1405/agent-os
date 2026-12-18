"""Workflow 5: evaluate a version, require approval, expose only that version over local MCP."""

import asyncio
import os
from collections.abc import Callable

import pytest
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from agentos_tests.gateway import ADA, CORE, GRACE, Client, error, expect, issues, unique, user_id
from agentos_tests.journeys import evaluate, publish_native, publish_revision

pytestmark = [
    pytest.mark.requires_stack,
    pytest.mark.requires_modules(
        *CORE, "studio", "runtime", "evaluations", "governance", "distribution"
    ),
    pytest.mark.requires_contracts(
        "identity", "studio", "runtime", "evaluations", "governance", "distribution"
    ),
]
MCP_PATH = os.environ.get("AGENTOS_TEST_MCP_PATH", "/mcp")


async def call_first_tool(
    url: str, token: str, arguments: dict[str, object]
) -> tuple[list[str], bool]:
    http = create_mcp_http_client(headers={"Authorization": f"Bearer {token}"})
    async with (
        http,
        streamable_http_client(url, http_client=http) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        tools = [tool.name for tool in (await session.list_tools()).tools]
        result = await session.call_tool(tools[0], arguments)
        return tools, result.isError


def exposure(agent_id: str, version: int) -> dict[str, object]:
    return {"agent_id": agent_id, "agent_version": version, "channel": "mcp"}


def test_only_the_approved_exact_version_is_exposed_over_local_mcp(
    sign_in: Callable[[str], Client], gateway_url: str
) -> None:
    grace, ada = sign_in(GRACE), sign_in(ADA)
    v1 = publish_native(grace, unique("Expense categorizer"), "Answer with the expense category.")
    agent_id = v1["agent_id"]
    result = evaluate(grace, agent_id, 1)
    assert (result["status"], result["agent_version"], result["case_count"]) == ("completed", 1, 2)

    policy = {
        "name": unique("MCP needs approval"),
        "action": "agent.distribute",
        "scope": "mcp",
        "enabled": True,
    }
    expect(ada.call("governance", "createPolicy", json=policy), 201)
    denied = grace.call("distribution", "createExposure", json=exposure(agent_id, 1))
    assert (error(denied), issues(denied)) == ((403, "forbidden"), ["approval_required"])

    request = {
        "agent_id": agent_id,
        "agent_version": 1,
        "action": "agent.distribute",
        "scope": "mcp",
    }
    approval = expect(grace.call("governance", "createApproval", json=request), 201)
    assert approval["status"] == "pending"
    decision = {"decision": "approved", "note": "Synthetic review"}
    own = grace.call(
        "governance", "decideApproval", path={"approval_id": approval["id"]}, json=decision
    )
    assert error(own) == (403, "forbidden"), "requesters must not approve their own request"
    decided = expect(
        ada.call(
            "governance", "decideApproval", path={"approval_id": approval["id"]}, json=decision
        ),
        200,
    )
    assert (decided["status"], decided["decided_by"], decided["agent_version"]) == (
        "approved",
        user_id(ADA),
        1,
    )

    exposed = expect(grace.call("distribution", "createExposure", json=exposure(agent_id, 1)), 201)
    v2 = publish_revision(grace, v1["draft_id"], "Answer with the category in capitals.")
    unapproved = grace.call(
        "distribution", "createExposure", json=exposure(agent_id, v2["version"])
    )
    assert (error(unapproved), issues(unapproved)) == ((403, "forbidden"), ["approval_required"])

    credential = expect(
        grace.call("distribution", "createTestCredential", json={"exposure_id": exposed["id"]}), 201
    )
    tools, failed = asyncio.run(
        call_first_tool(gateway_url + MCP_PATH, credential["token"], {"text": "Taxi receipt 12.50"})
    )
    assert (tools, failed) == ([exposed["tool_name"]], False)
    runs = expect(grace.call("runtime", "listRuns", params={"agent_id": agent_id}), 200)["items"]
    assert [(run["agent_version"], run["status"]) for run in runs] == [(1, "succeeded")]

    channels = expect(grace.call("distribution", "listChannels"), 200)["items"]
    assert sorted(channel["id"] for channel in channels) == ["chatgpt", "claude", "copilot", "mcp"]
    assert [channel["id"] for channel in channels if channel["status"] == "published"] == []
