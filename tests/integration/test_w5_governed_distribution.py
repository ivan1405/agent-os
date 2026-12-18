"""Workflow 5: evaluate a version, require approval, expose only that version over local MCP."""

import asyncio
import os
from collections.abc import Callable
from typing import Any

import pytest
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from agentos_tests.gateway import (
    ADA,
    CORE,
    GRACE,
    Client,
    error,
    eventually,
    expect,
    issues,
    unique,
    user_id,
)
from agentos_tests.journeys import create_dataset, publish_native, publish_revision, score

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


def summary(run: dict[str, Any]) -> tuple[object, ...]:
    return tuple(
        run[key] for key in ("outcome", "agent_version", "total", "passed", "failed", "pass_rate")
    )


def exposure(agent_id: str, version: int) -> dict[str, object]:
    return {"agent_id": agent_id, "agent_version": version, "channel": "mcp"}


def test_only_the_approved_exact_version_is_exposed_over_local_mcp(
    sign_in: Callable[[str], Client], gateway_url: str
) -> None:
    grace, ada = sign_in(GRACE), sign_in(ADA)
    v1 = publish_native(grace, unique("Expense categorizer"), "Answer with the expense category.")
    agent_id = v1["agent_id"]
    dataset = create_dataset(grace, agent_id)
    failing = score(grace, dataset, 1, {"taxi": "travel", "lunch": "travel"})
    assert summary(failing) == ("failed", 1, 2, 1, 1, "0.5000")

    policy = {
        "name": unique("MCP needs a passing evaluation"),
        "action": "agent.distribute",
        "scope": "mcp",
        "require_passing_evaluation": True,
        "evaluation_suite_id": dataset["id"],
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
    path = {"approval_id": approval["id"]}
    own = grace.call("governance", "decideApproval", path=path, json=decision)
    assert error(own) == (403, "forbidden"), "requesters must not approve their own request"

    def blocked_by_failure() -> tuple[tuple[int, str], list[str]] | None:
        response = ada.call("governance", "decideApproval", path=path, json=decision)
        outcome = (error(response), issues(response))
        return outcome if outcome[1] == ["evaluation_failed"] else None

    assert eventually(blocked_by_failure) == ((412, "precondition_failed"), ["evaluation_failed"])
    passing = score(grace, dataset, 1, {"taxi": "travel", "lunch": "meals"})
    assert summary(passing) == ("passed", 1, 2, 2, 0, "1.0000")

    def approved() -> dict[str, Any] | None:
        response = ada.call("governance", "decideApproval", path=path, json=decision)
        return expect(response, 200) if response.status_code == 200 else None

    decided = eventually(approved)
    assert (
        decided["status"],
        decided["decided_by"],
        decided["agent_version"],
        decided["digest"],
    ) == (
        "approved",
        user_id(ADA),
        1,
        v1["digest"],
    )
    evidence = {
        key: decided["evaluation"][key]
        for key in ("evaluation_id", "suite_id", "outcome", "passed", "failed")
    }
    assert evidence == {
        "evaluation_id": passing["id"],
        "suite_id": dataset["id"],
        "outcome": "passed",
        "passed": 2,
        "failed": 0,
    }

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
