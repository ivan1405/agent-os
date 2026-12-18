"""Workflow 5: evaluate a version, require approval, distribute only that version over local MCP."""

import asyncio
import os
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from mcp import ClientSession
from mcp.client.streamable_http import create_mcp_http_client, streamable_http_client

from agentos_tests.gateway import (
    ADA,
    CORE,
    GRACE,
    OPERATOR,
    Client,
    error,
    eventually,
    expect,
    issues,
    unique,
    user_id,
)
from agentos_tests.journeys import (
    TERMINAL,
    approvals_required,
    create_dataset,
    licensed_modules,
    policy_in_force,
    publish_native,
    publish_revision,
    score,
)

pytestmark = [
    pytest.mark.requires_stack,
    pytest.mark.requires_modules(
        *CORE, "studio", "runtime", "evaluations", "governance", "distribution"
    ),
    pytest.mark.requires_contracts(
        "identity", "studio", "runtime", "evaluations", "governance", "distribution"
    ),
]
MCP_PATH = os.environ.get("AGENTOS_TEST_MCP_PATH", "/mcp/v1")


@pytest.fixture(autouse=True)
def northwind_licenses(sign_in: Callable[[str], Client]) -> Iterator[None]:
    with licensed_modules(
        sign_in(OPERATOR),
        "northwind",
        "studio",
        "runtime",
        "model-gateway",
        "evaluations",
        "governance",
        "distribution",
    ):
        yield


async def use_mcp(url: str, token: str, agent_id: str) -> dict[str, Any]:
    """List tools and agents, invoke the approved version, then try the unapproved one."""
    http = create_mcp_http_client(headers={"Authorization": f"Bearer {token}"})
    text = {"text": "Taxi receipt 12.50"}
    async with (
        http,
        streamable_http_client(url, http_client=http) as (read, write, _),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        tools = sorted(tool.name for tool in (await session.list_tools()).tools)
        listed = await session.call_tool("list_agents", {})
        approved = await session.call_tool(
            "invoke_agent", {"agent_id": agent_id, "version": 1, "input": text}
        )
        unapproved = await session.call_tool(
            "invoke_agent", {"agent_id": agent_id, "version": 2, "input": text}
        )
    agents = (listed.structuredContent or {}).get("agents", [])
    run = approved.structuredContent or {}
    return {
        "tools": tools,
        "agents": [(agent["agent_id"], agent["version"]) for agent in agents],
        "approved": (approved.isError, run.get("agent_id"), run.get("version")),
        "unapproved_is_error": unapproved.isError,
    }


@pytest.fixture
def distribution_needs_approval(sign_in: Callable[[str], Client]) -> Iterator[None]:
    with approvals_required(sign_in(ADA), "agent.distribute"):
        yield


def summary(run: dict[str, Any]) -> tuple[object, ...]:
    return tuple(
        run[key] for key in ("outcome", "agent_version", "total", "passed", "failed", "pass_rate")
    )


def mcp_channel(agent_id: str, version: int) -> dict[str, object]:
    return {
        "type": "mcp",
        "agent_id": agent_id,
        "agent_version": version,
        "display_name": unique("Expense categorizer MCP"),
    }


def test_only_the_approved_exact_version_is_exposed_over_local_mcp(
    sign_in: Callable[[str], Client], gateway_url: str, distribution_needs_approval: None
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
    with policy_in_force(ada, policy):
        denied = ada.call("distribution", "createChannel", json=mcp_channel(agent_id, 1))
        assert (error(denied), issues(denied)) == ((403, "forbidden"), ["approval_missing"])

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

        assert eventually(blocked_by_failure) == (
            (412, "precondition_failed"),
            ["evaluation_failed"],
        )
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

        channel = expect(
            ada.call("distribution", "createChannel", json=mcp_channel(agent_id, 1)), 201
        )
        assert (channel["type"], channel["agent_version"], channel["state"]) == ("mcp", 1, "active")
        v2 = publish_revision(grace, v1["draft_id"], "Answer with the category in capitals.")
        unapproved = ada.call(
            "distribution", "createChannel", json=mcp_channel(agent_id, v2["version"])
        )
        assert (error(unapproved), issues(unapproved)) == ((403, "forbidden"), ["approval_missing"])

        credential = expect(
            ada.call(
                "distribution",
                "issueCredential",
                json={"name": unique("Local MCP client"), "channel_id": channel["id"]},
            ),
            201,
        )
        mcp = asyncio.run(use_mcp(gateway_url + MCP_PATH, credential["token"], agent_id))
        assert mcp == {
            "tools": ["get_run_status", "invoke_agent", "list_agents"],
            "agents": [(agent_id, 1)],
            "approved": (False, agent_id, 1),
            "unapproved_is_error": True,
        }

        def finished_runs() -> list[tuple[int, str]] | None:
            runs = expect(grace.call("runtime", "listRuns", params={"agent_id": agent_id}), 200)
            states = [(run["agent_version"], run["status"]) for run in runs["items"]]
            return states if states and all(status in TERMINAL for _, status in states) else None

        assert eventually(finished_runs) == [(1, "succeeded")]

        types = expect(grace.call("distribution", "listChannelTypes"), 200)
        assert sorted(item["type"] for item in types) == ["chatgpt", "claude", "copilot", "mcp"]
        channels = expect(grace.call("distribution", "listChannels"), 200)["items"]
        assert [
            (c["agent_version"], c["state"]) for c in channels if c["agent_id"] == agent_id
        ] == [(1, "active")]
