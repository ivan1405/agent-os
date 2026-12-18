import json
from collections.abc import Callable
from typing import Any
from uuid import UUID

import httpx
import pytest
from agentos_auth import EntitlementClient, ServiceTokenProvider

from agentos_runtime.adapters.clients import (
    HttpApprovalRequirements,
    HttpGovernance,
    HttpLicensing,
    HttpModelGateway,
    HttpRegistry,
    StaticApprovalRequirements,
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


def decision(**overrides: Any) -> dict[str, Any]:
    body = {
        "decision": "allow",
        "reason": "allowed",
        "agent_id": str(AGENT),
        "version": 1,
        "version_status": "published",
        "digest": DIGEST,
        "kind": "native",
    }
    body.update(overrides)
    return body


def version_body(**overrides: Any) -> dict[str, Any]:
    body = {
        "agent_id": str(AGENT),
        "version": 1,
        "status": "published",
        "digest": DIGEST,
        "source": "studio",
        "published_by": BUILDER,
        "published_at": "2026-12-18T19:00:00Z",
        "withdrawn_at": None,
        "tenant_id": str(TENANT),
        "kind": "native",
        "snapshot": definition() | {"has_instructions": True},
    }
    body.update(overrides)
    return body


def registry(
    core: FakeCore, check: httpx.Response | None = None, found: httpx.Response | None = None
) -> None:
    def handle(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/internal/v1/access-checks":
            return check or httpx.Response(200, json=decision())
        return found or httpx.Response(200, json=version_body())

    route(core, "registry.test", handle)


async def test_registry_launch_checks_access_then_loads_the_exact_snapshot(
    core: FakeCore, upstream: httpx.AsyncClient, tokens: ServiceTokenProvider
) -> None:
    registry(core)
    published = await HttpRegistry(upstream, "http://registry.test", tokens).launch(
        TENANT, AGENT, 1, Actor(UUID(BUILDER), "viewer", "distribution")
    )
    assert (published.version, published.digest, published.definition.model) == (
        1,
        DIGEST,
        "sim-small",
    )
    assert (published.definition.limits.timeout_ms, published.definition.limits.max_steps) == (
        30_000,
        4,
    )
    check, load = core.requests[-2:]
    assert (check.method, check.url.path) == ("POST", "/internal/v1/access-checks")
    assert json.loads(check.content) == {
        "tenant_id": str(TENANT),
        "principal": {"user_id": BUILDER, "role": "viewer"},
        "action": "launch",
        "agent_id": str(AGENT),
        "version": 1,
    }
    assert (load.method, load.url.path, dict(load.url.params)) == (
        "GET",
        f"/internal/v1/agents/{AGENT}/versions/1",
        {"tenant_id": str(TENANT)},
    )
    assert all(r.headers["authorization"].startswith("Bearer ") for r in (check, load))


def deny(reason: str) -> httpx.Response:
    return httpx.Response(200, json=decision(decision="deny", reason=reason, digest=None))


@pytest.mark.parametrize(
    ("check", "found", "expected", "reason"),
    [
        (deny("not_found"), None, AgentNotFound, None),
        (deny("not_visible"), None, AgentNotFound, None),
        (deny("version_withdrawn"), None, LaunchDenied, "version_withdrawn"),
        (deny("version_not_found"), None, LaunchDenied, "version_not_published"),
        (deny("role_insufficient"), None, LaunchDenied, "access_denied"),
        (deny("agent_not_launchable"), None, LaunchDenied, "access_denied"),
        (httpx.Response(200, json=decision(version=2)), None, DependencyUnavailable, None),
        (httpx.Response(200, json={"decision": "maybe"}), None, DependencyUnavailable, None),
        (httpx.Response(403, json={}), None, DependencyUnavailable, None),
        (httpx.Response(500), None, DependencyUnavailable, None),
        (None, httpx.Response(404, json={}), AgentNotFound, None),
        (None, httpx.Response(500), DependencyUnavailable, None),
        (None, httpx.Response(200, json=version_body(status="withdrawn")), LaunchDenied, "version_withdrawn"),
        (None, httpx.Response(200, json=version_body(kind="external")), LaunchDenied, "access_denied"),
        (None, httpx.Response(200, json=version_body(digest="sha256:" + "0" * 64)), DependencyUnavailable, None),
        (None, httpx.Response(200, json=version_body(tenant_id=str(UUID(int=7)))), DependencyUnavailable, None),
        (None, httpx.Response(200, json=version_body(snapshot={"model": None})), DependencyUnavailable, None),
    ],
)  # fmt: skip
async def test_registry_failures_deny(
    core: FakeCore,
    upstream: httpx.AsyncClient,
    tokens: ServiceTokenProvider,
    check: httpx.Response | None,
    found: httpx.Response | None,
    expected: type[Exception],
    reason: str | None,
) -> None:
    registry(core, check, found)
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


async def test_registry_launch_for_a_service_acting_alone_loads_only_the_version(
    core: FakeCore, upstream: httpx.AsyncClient, tokens: ServiceTokenProvider
) -> None:
    registry(core)
    published = await HttpRegistry(upstream, "http://registry.test", tokens).launch(
        TENANT, AGENT, 1, Actor(None, "service", "evaluations")
    )
    assert published.digest == DIGEST
    assert [(r.method, r.url.path) for r in core.requests] == [
        ("GET", f"/internal/v1/agents/{AGENT}/versions/1")
    ]


def _decision(allowed: bool, reason: str) -> dict[str, Any]:
    return {
        "allowed": allowed,
        "required": True,
        "reason": reason,
        "approval_id": None,
        "policy_id": None,
        "policy_revision": None,
        "checked_at": "2026-12-18T19:30:00Z",
    }


@pytest.mark.parametrize(("allowed", "reason"), [(True, "approved"), (False, "approval_pending")])
async def test_governance_decision(
    core: FakeCore,
    upstream: httpx.AsyncClient,
    tokens: ServiceTokenProvider,
    allowed: bool,
    reason: str,
) -> None:
    route(core, "governance.test", lambda _: httpx.Response(200, json=_decision(allowed, reason)))
    decision = await HttpGovernance(upstream, "http://governance.test", tokens).decide(
        TENANT, AGENT, 1, action="agent.execute", digest=DIGEST
    )
    assert (decision.allowed, decision.reason) == (allowed, reason)
    request = core.requests[-1]
    assert (request.method, request.url.path) == ("POST", "/internal/v1/decisions")
    assert json.loads(request.content) == {
        "tenant_id": str(TENANT),
        "agent_id": str(AGENT),
        "agent_version": 1,
        "action": "agent.execute",
        "digest": DIGEST,
    }


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(503, json={"error": {"code": "dependency_unavailable", "message": "x"}}),
        httpx.Response(403, json={"error": {"code": "forbidden", "message": "x"}}),
        httpx.Response(202, json=_decision(True, "approved")),
        httpx.Response(200, json={"allowed": "yes"}),
        httpx.Response(200, json=["allowed"]),
        httpx.Response(200, content=b"not json"),
    ],
)
async def test_governance_doubt_is_unavailable(
    core: FakeCore,
    upstream: httpx.AsyncClient,
    tokens: ServiceTokenProvider,
    response: httpx.Response,
) -> None:
    route(core, "governance.test", lambda _: response)
    with pytest.raises(DependencyUnavailable) as raised:
        await HttpGovernance(upstream, "http://governance.test", tokens).decide(
            TENANT, AGENT, 1, action="agent.execute", digest=DIGEST
        )
    assert raised.value.dependency == "governance"


async def test_identity_requirements(
    core: FakeCore, upstream: httpx.AsyncClient, tokens: ServiceTokenProvider
) -> None:
    body = {"required_actions": ["agent.execute", "agent.list"]}
    route(core, "identity.test", lambda _: httpx.Response(200, json=body))
    requirements = HttpApprovalRequirements(upstream, "http://identity.test", tokens)
    assert await requirements.required_actions(TENANT) == {"agent.execute", "agent.list"}
    assert core.requests[-1].url.path == f"/internal/v1/tenants/{TENANT}/approval-requirements"


@pytest.mark.parametrize(
    "response",
    [httpx.Response(404), httpx.Response(200, json={"required_actions": "agent.execute"})],
)
async def test_identity_requirements_unknown_is_unavailable(
    core: FakeCore,
    upstream: httpx.AsyncClient,
    tokens: ServiceTokenProvider,
    response: httpx.Response,
) -> None:
    route(core, "identity.test", lambda _: response)
    with pytest.raises(DependencyUnavailable) as raised:
        await HttpApprovalRequirements(upstream, "http://identity.test", tokens).required_actions(
            TENANT
        )
    assert raised.value.dependency == "identity"


async def test_static_requirements_for_development() -> None:
    static = StaticApprovalRequirements.parse(json.dumps({str(TENANT): ["agent.execute"]}))
    assert await static.required_actions(TENANT) == {"agent.execute"}
    assert await static.required_actions(AGENT) == frozenset()
    with pytest.raises(ValueError, match="JSON object"):
        StaticApprovalRequirements.parse("[]")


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
