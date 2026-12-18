import json
from collections.abc import Callable
from typing import Any
from uuid import UUID

import httpx
import pytest
from agentos_auth import EntitlementClient, ServiceTokenProvider

from agentos_runtime.adapters.clients import (
    HttpGovernance,
    HttpLicensing,
    HttpModelGateway,
    HttpRegistry,
)
from agentos_runtime.application.ports import (
    Actor,
    AgentNotFound,
    DependencyUnavailable,
    LaunchDenied,
    ModelCall,
    ModelFailure,
    ToolCall,
)
from agentos_runtime.domain.pricing import Tokens
from agentos_runtime.domain.runs import ErrorCode
from tests.conftest import BUILDER, TENANT, FakeCore
from tests.fakes import AGENT, definition, digest_of

ACTOR = Actor(UUID(BUILDER), "builder")
DIGEST = digest_of(definition())


@pytest.fixture
def tokens(upstream: httpx.AsyncClient) -> ServiceTokenProvider:
    return ServiceTokenProvider("http://identity.test", "runtime", "secret", upstream)


def route(core: FakeCore, host: str, handler: Callable[[httpx.Request], httpx.Response]) -> None:
    core.others[host] = handler


def launch_body(**overrides: Any) -> dict[str, Any]:
    body = {
        "agent_id": str(AGENT),
        "version": 1,
        "status": "published",
        "digest": DIGEST,
        "approval_required": False,
        "definition": definition(),
    }
    body.update(overrides)
    return body


async def test_registry_launch_sends_exact_version_and_actor(
    core: FakeCore, upstream: httpx.AsyncClient, tokens: ServiceTokenProvider
) -> None:
    route(core, "registry.test", lambda _: httpx.Response(200, json=launch_body()))
    registry = HttpRegistry(upstream, "http://registry.test", tokens)
    published = await registry.launch(
        TENANT, AGENT, 1, Actor(UUID(BUILDER), "viewer", "distribution")
    )
    assert (published.version, published.digest, published.definition.model) == (
        1,
        DIGEST,
        "sim-small",
    )
    request = core.requests[-1]
    assert request.url.path == f"/internal/v1/agents/{AGENT}/versions/1/launch"
    assert dict(request.url.params) == {
        "tenant_id": str(TENANT),
        "user_id": BUILDER,
        "role": "viewer",
        "via": "distribution",
    }
    assert request.headers["authorization"].startswith("Bearer ")


@pytest.mark.parametrize(
    ("response", "expected", "reason"),
    [
        (
            httpx.Response(
                403,
                json={"error": {"code": "forbidden", "message": "x", "details": [{"field": "agent_version", "issue": "version_withdrawn"}]}},
            ),
            LaunchDenied,
            "version_withdrawn",
        ),
        (httpx.Response(403, json={"error": {"code": "forbidden", "message": "x"}}), LaunchDenied, "access_denied"),
        (httpx.Response(200, json=launch_body(status="withdrawn")), LaunchDenied, "version_withdrawn"),
        (httpx.Response(200, json=launch_body(status="draft")), LaunchDenied, "version_not_published"),
        (httpx.Response(404, json={}), AgentNotFound, None),
        (httpx.Response(500), DependencyUnavailable, None),
        (httpx.Response(200, json={"status": "published"}), DependencyUnavailable, None),
        (httpx.Response(200, json=launch_body(definition={"name": "x"})), DependencyUnavailable, None),
    ],
)  # fmt: skip
async def test_registry_failures_deny(
    core: FakeCore,
    upstream: httpx.AsyncClient,
    tokens: ServiceTokenProvider,
    response: httpx.Response,
    expected: type[Exception],
    reason: str | None,
) -> None:
    route(core, "registry.test", lambda _: response)
    with pytest.raises(expected) as raised:
        await HttpRegistry(upstream, "http://registry.test", tokens).launch(TENANT, AGENT, 1, ACTOR)
    if reason is not None:
        assert isinstance(raised.value, LaunchDenied)
        assert raised.value.reason == reason


async def test_registry_unreachable_is_unavailable(
    core: FakeCore, upstream: httpx.AsyncClient, tokens: ServiceTokenProvider
) -> None:
    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused", request=request)

    route(core, "registry.test", refuse)
    with pytest.raises(DependencyUnavailable):
        await HttpRegistry(upstream, "http://registry.test", tokens).launch(TENANT, AGENT, 1, ACTOR)


@pytest.mark.parametrize(
    ("response", "decision"),
    [
        (httpx.Response(200, json={"decision": "approved", "agent_version": 1, "digest": DIGEST}), "approved"),
        (httpx.Response(404, json={}), "none"),
    ],
)  # fmt: skip
async def test_governance_decisions(
    core: FakeCore,
    upstream: httpx.AsyncClient,
    tokens: ServiceTokenProvider,
    response: httpx.Response,
    decision: str,
) -> None:
    route(core, "governance.test", lambda _: response)
    approval = await HttpGovernance(upstream, "http://governance.test", tokens).approval(
        TENANT, AGENT, 1, DIGEST
    )
    assert approval.decision == decision
    assert dict(core.requests[-1].url.params) == {
        "tenant_id": str(TENANT),
        "agent_id": str(AGENT),
        "agent_version": "1",
        "digest": DIGEST,
    }


@pytest.mark.parametrize(
    "response", [httpx.Response(503), httpx.Response(200, json={"decision": "maybe"})]
)
async def test_governance_doubt_is_unavailable(
    core: FakeCore,
    upstream: httpx.AsyncClient,
    tokens: ServiceTokenProvider,
    response: httpx.Response,
) -> None:
    route(core, "governance.test", lambda _: response)
    with pytest.raises(DependencyUnavailable):
        await HttpGovernance(upstream, "http://governance.test", tokens).approval(
            TENANT, AGENT, 1, DIGEST
        )


async def test_licensing_adapter(
    core: FakeCore, upstream: httpx.AsyncClient, tokens: ServiceTokenProvider
) -> None:
    licensing = HttpLicensing(EntitlementClient("http://licensing.test", tokens, upstream))
    core.entitlements[(str(TENANT), "governance")] = "expired"
    assert await licensing.active(TENANT, "runtime") is True
    assert await licensing.active(TENANT, "governance") is False
    core.licensing_status = 503
    with pytest.raises(DependencyUnavailable):
        await licensing.active(TENANT, "runtime")


CALL = ModelCall(
    tenant_id=TENANT,
    request_id="run_0123:1",
    provider="local",
    model="sim-small",
    instructions="Answer in one sentence.",
    messages=[{"role": "user", "text": '{"question": "hi"}'}],
    tools=[],
    max_output_tokens=256,
    timeout_ms=20_000,
)


async def test_gateway_success_is_normalized(
    core: FakeCore, upstream: httpx.AsyncClient, tokens: ServiceTokenProvider
) -> None:
    body = {
        "provider": "local",
        "model": "sim-small",
        "simulated": True,
        "output": {
            "text": None,
            "tool_calls": [{"call_id": "call_1", "name": "catalog_search", "arguments": {"query": "hardware"}}],
        },
        "stop_reason": "tool_use",
        "usage": {"input_uncached": 12, "cache_read": 0, "cache_write": 0, "output": 9, "reasoning": None},
        "provider_request_id": None,
        "latency_ms": 3,
    }  # fmt: skip
    route(core, "model-gateway.test", lambda _: httpx.Response(200, json=body))
    result = await HttpModelGateway(upstream, "http://model-gateway.test", tokens).complete(CALL)
    assert result.tool_calls == [ToolCall("call_1", "catalog_search", {"query": "hardware"})]
    assert result.tokens == Tokens(input_uncached=12, output=9)
    assert (result.simulated, result.stop_reason, result.latency_ms) == (True, "tool_use", 3)
    sent = json.loads(core.requests[-1].content)
    assert sent == {
        "tenant_id": str(TENANT),
        "request_id": "run_0123:1",
        "provider": "local",
        "model": "sim-small",
        "instructions": "Answer in one sentence.",
        "messages": [{"role": "user", "text": '{"question": "hi"}'}],
        "tools": [],
        "max_output_tokens": 256,
        "timeout_ms": 20_000,
    }


def _error(status: int, code: str, **details: str) -> httpx.Response:
    return httpx.Response(
        status,
        json={
            "error": {
                "code": code,
                "message": "synthetic",
                "details": [{"field": k.replace("_", "."), "issue": v} for k, v in details.items()],
            }
        },
    )


@pytest.mark.parametrize(
    ("response", "code", "processed", "retryable"),
    [
        (_error(502, "dependency_unavailable", provider_error="connection", provider_outcome="not_processed", provider_retryable="true"), ErrorCode.PROVIDER_UNAVAILABLE, False, True),
        (_error(429, "rate_limited", provider_error="rate_limited", provider_outcome="not_processed", provider_retryable="true"), ErrorCode.PROVIDER_RATE_LIMITED, False, True),
        (_error(502, "dependency_unavailable", provider_error="server_error", provider_outcome="unknown", provider_retryable="false"), ErrorCode.PROVIDER_OUTCOME_UNKNOWN, None, False),
        (_error(422, "validation_failed", provider_error="not_configured", provider_outcome="not_processed", provider_retryable="false"), ErrorCode.MODEL_NOT_CONFIGURED, False, False),
        (_error(400, "bad_request", provider_error="invalid_request", provider_outcome="not_processed", provider_retryable="false"), ErrorCode.PROVIDER_REJECTED, False, False),
        (_error(403, "module_not_licensed", provider_outcome="not_processed"), ErrorCode.LICENSE_REVOKED, False, False),
        (_error(503, "dependency_unavailable", provider_outcome="not_processed"), ErrorCode.DEPENDENCY_UNAVAILABLE, False, True),
        (httpx.Response(504), ErrorCode.PROVIDER_OUTCOME_UNKNOWN, None, False),
        (httpx.Response(200, json={"unexpected": True}), ErrorCode.PROVIDER_OUTCOME_UNKNOWN, None, False),
    ],
)  # fmt: skip
async def test_gateway_failures_keep_outcome_certainty(
    core: FakeCore,
    upstream: httpx.AsyncClient,
    tokens: ServiceTokenProvider,
    response: httpx.Response,
    code: ErrorCode,
    processed: bool | None,
    retryable: bool,
) -> None:
    route(core, "model-gateway.test", lambda _: response)
    with pytest.raises(ModelFailure) as raised:
        await HttpModelGateway(upstream, "http://model-gateway.test", tokens).complete(CALL)
    assert (raised.value.code, raised.value.processed, raised.value.retryable) == (
        code,
        processed,
        retryable,
    )


@pytest.mark.parametrize(
    ("error", "code", "processed"),
    [
        (httpx.ConnectError, ErrorCode.PROVIDER_UNAVAILABLE, False),
        (httpx.ReadTimeout, ErrorCode.PROVIDER_OUTCOME_UNKNOWN, None),
        (httpx.RemoteProtocolError, ErrorCode.PROVIDER_OUTCOME_UNKNOWN, None),
    ],
)
async def test_gateway_transport_errors(
    core: FakeCore,
    upstream: httpx.AsyncClient,
    tokens: ServiceTokenProvider,
    error: type[httpx.TransportError],
    code: ErrorCode,
    processed: bool | None,
) -> None:
    def fail(request: httpx.Request) -> httpx.Response:
        raise error("synthetic", request=request)

    route(core, "model-gateway.test", fail)
    with pytest.raises(ModelFailure) as raised:
        await HttpModelGateway(upstream, "http://model-gateway.test", tokens).complete(CALL)
    assert (raised.value.code, raised.value.processed) == (code, processed)
