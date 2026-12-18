from uuid import UUID, uuid4

import httpx2

from agentos_distribution.adapters.mcp_probe import McpConnectionProbe, _lists, _reason

AGENT = UUID("7c1e2d3f-0a1b-4c2d-8e3f-4a5b6c7d8e01")


def status_error(code: int) -> httpx2.HTTPStatusError:
    request = httpx2.Request("POST", "https://agents.example.com/mcp/v1")
    return httpx2.HTTPStatusError(
        "refused", request=request, response=httpx2.Response(code, request=request)
    )


def test_unauthorized_is_found_inside_task_group_errors() -> None:
    error = BaseExceptionGroup("transport", [RuntimeError("x"), status_error(401)])
    assert _reason(ExceptionGroup("outer", [error]), []) == "unauthorized"


def test_status_seen_on_the_wire_explains_generic_sdk_errors() -> None:
    assert _reason(RuntimeError("Server returned an error response"), [200, 401]) == "unauthorized"
    assert _reason(RuntimeError("Server returned an error response"), [503]) == "http_error"


def test_other_http_errors_and_network_failures() -> None:
    assert _reason(status_error(502), []) == "http_error"
    assert _reason(ConnectionError("refused"), [200]) == "unreachable"


def test_agent_must_be_listed_with_the_exact_version() -> None:
    listed = {"agents": [{"agent_id": str(AGENT), "version": 2}]}
    assert _lists(listed, AGENT, 2) is True
    assert _lists(listed, AGENT, 3) is False
    assert _lists({"agents": "nope"}, AGENT, 2) is False
    assert _lists(None, AGENT, 2) is False


async def test_external_probe_refuses_hosts_that_resolve_to_private_addresses() -> None:
    result = await McpConnectionProbe(timeout_seconds=1.0).probe(
        "https://localhost:9/mcp/v1", "aosmcp_synthetic", uuid4(), 1, public=True
    )
    assert (result.passed, result.reason, result.tool_names, result.agent_listed) == (
        False,
        "non_public_address",
        (),
        False,
    )
