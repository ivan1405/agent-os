import json
from uuid import UUID

import httpx
import pytest

from agentos_evaluations.adapters.runtime import RuntimeLiveRunner
from agentos_evaluations.application.ports import ExecutionFailedError, PortUnavailableError

TENANT = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
AGENT = UUID("7a1b2c3d-0000-4000-8000-00000000000a")


class Tokens:
    async def headers(self) -> dict[str, str]:
        return {"Authorization": "Bearer evaluations-token"}


def runner(handler: httpx.MockTransport) -> RuntimeLiveRunner:
    return RuntimeLiveRunner("http://runtime:8000/", Tokens(), httpx.AsyncClient(transport=handler))


async def test_executes_the_exact_version_for_evaluation() -> None:
    seen: list[dict[str, object]] = []

    def handle(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/internal/v1/executions"
        assert request.headers["authorization"] == "Bearer evaluations-token"
        seen.append(json.loads(request.content))
        return httpx.Response(200, json={"output": {"decision": "refund"}})

    output = await runner(httpx.MockTransport(handle)).execute(TENANT, AGENT, 2, {"q": "refund?"})
    assert output == {"decision": "refund"}
    assert seen == [
        {
            "tenant_id": str(TENANT),
            "agent_id": str(AGENT),
            "agent_version": 2,
            "input": {"q": "refund?"},
            "purpose": "evaluation",
        }
    ]


@pytest.mark.parametrize("response", [httpx.Response(403), httpx.Response(200, json={})])
async def test_a_refused_or_empty_execution_fails_the_case(response: httpx.Response) -> None:
    with pytest.raises(ExecutionFailedError):
        await runner(httpx.MockTransport(lambda _: response)).execute(TENANT, AGENT, 1, "x")


async def test_an_unreachable_runtime_is_unavailable() -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("down", request=request)

    for transport in (
        httpx.MockTransport(refuse),
        httpx.MockTransport(lambda _: httpx.Response(503)),
    ):
        with pytest.raises(PortUnavailableError):
            await runner(transport).execute(TENANT, AGENT, 1, "x")
