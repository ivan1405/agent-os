import json
from collections.abc import Callable
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

import httpx
import pytest
from agentos_auth import ServiceTokenProvider

from agentos_studio.adapters.registry import HttpRegistry
from agentos_studio.application.ports import (
    PublishedVersion,
    RegistryRejected,
    RegistryUnavailable,
)
from tests.conftest import TENANT, FakeCore

AGENT = UUID("7a1c0000-0000-4000-8000-000000000001")
BODY: dict[str, Any] = {"tenant_id": str(TENANT), "snapshot": {"instructions": "Synthetic."}}
VERSION = {
    "tenant_id": str(TENANT),
    "agent_id": str(AGENT),
    "version": 2,
    "digest": "sha256:" + "a" * 64,
    "published_at": "2026-12-18T20:00:00Z",
    "status": "published",
}
Handler = Callable[[httpx.Request], httpx.Response]


def registry(core: FakeCore, handler: Handler) -> HttpRegistry:
    core.others["registry.test"] = handler
    http = httpx.AsyncClient(transport=httpx.MockTransport(core))
    tokens = ServiceTokenProvider("http://identity.test", "studio", "synthetic-secret", http)
    return HttpRegistry(http, "http://registry.test/", tokens)


async def test_publish_sends_key_token_and_body_and_parses_the_version(core: FakeCore) -> None:
    client = registry(core, lambda request: httpx.Response(201, json=VERSION))
    version = await client.publish_version(AGENT, BODY, "studio-key-1")
    assert version == PublishedVersion(
        AGENT, 2, "sha256:" + "a" * 64, datetime(2026, 12, 18, 20, 0, tzinfo=UTC)
    )
    (request,) = core.requests
    assert request.method == "POST"
    assert request.url.path == f"/internal/v1/agents/{AGENT}/versions"
    assert request.headers["idempotency-key"] == "studio-key-1"
    assert request.headers["authorization"].startswith("Bearer ey")
    assert json.loads(request.content) == BODY


async def test_create_agent_returns_the_registry_id(core: FakeCore) -> None:
    answer = {"id": str(AGENT), "tenant_id": str(TENANT), "kind": "native", "name": "A"}
    client = registry(core, lambda request: httpx.Response(201, json=answer))
    assert await client.create_agent({"tenant_id": str(TENANT)}, "studio-agent-1") == AGENT
    assert core.requests[0].url.path == "/internal/v1/agents"
    assert core.requests[0].headers["idempotency-key"] == "studio-agent-1"


@pytest.mark.parametrize("status", [403, 404, 409, 422])
async def test_definite_refusals_carry_status_and_details(core: FakeCore, status: int) -> None:
    error = {
        "error": {
            "code": "validation_failed",
            "message": "No.",
            "details": [{"field": "snapshot.tools[0]", "issue": "unknown_tool"}],
        }
    }
    client = registry(core, lambda request: httpx.Response(status, json=error))
    with pytest.raises(RegistryRejected) as raised:
        await client.publish_version(AGENT, BODY, "k")
    assert raised.value.status == status
    assert raised.value.details == [{"field": "snapshot.tools[0]", "issue": "unknown_tool"}]


def _timeout(request: httpx.Request) -> httpx.Response:
    raise httpx.ConnectTimeout("synthetic timeout", request=request)


@pytest.mark.parametrize(
    "handler",
    [
        lambda request: httpx.Response(500),
        lambda request: httpx.Response(503),
        lambda request: httpx.Response(429),
        lambda request: httpx.Response(201, text="not json"),
        lambda request: httpx.Response(201, json={**VERSION, "tenant_id": str(AGENT)}),
        lambda request: httpx.Response(201, json={**VERSION, "version": "two"}),
        _timeout,
    ],
    ids=["500", "503", "429", "not-json", "other-tenant", "bad-version", "timeout"],
)
async def test_no_definite_answer_is_unavailable(core: FakeCore, handler: Handler) -> None:
    with pytest.raises(RegistryUnavailable):
        await registry(core, handler).publish_version(AGENT, BODY, "k")


async def test_a_non_native_agent_answer_is_unavailable(core: FakeCore) -> None:
    answer = {"id": str(AGENT), "tenant_id": str(TENANT), "kind": "external"}
    client = registry(core, lambda request: httpx.Response(201, json=answer))
    with pytest.raises(RegistryUnavailable):
        await client.create_agent({"tenant_id": str(TENANT)}, "k")
