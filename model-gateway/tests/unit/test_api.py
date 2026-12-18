from collections.abc import Callable
from typing import Any

import httpx

from tests.conftest import TENANT, FakeCore

BODY: dict[str, Any] = {
    "tenant_id": TENANT,
    "request_id": "run_01:step_1",
    "provider": "local",
    "model": "sim-small",
    "instructions": "Answer briefly.",
    "messages": [{"role": "user", "text": "List hardware."}],
}


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def test_runtime_receives_a_simulated_completion(
    client: httpx.AsyncClient, service_token: Callable[[str], str]
) -> None:
    response = await client.post(
        "/internal/v1/completions", json=BODY, headers=bearer(service_token("runtime"))
    )

    assert response.status_code == 200
    body = response.json()
    assert isinstance(body.pop("latency_ms"), int)
    assert body == {
        "provider": "local",
        "model": "sim-small",
        "simulated": True,
        "output": {
            "text": "Simulated sim-small response; no model was called. "
            "Instructions e68562472088, input bf43e9a1bcfc.",
            "tool_calls": [],
        },
        "stop_reason": "end",
        "usage": {
            "input_uncached": 8,
            "cache_read": 0,
            "cache_write": 0,
            "output": 25,
            "reasoning": None,
        },
        "provider_request_id": None,
    }


async def test_only_runtime_may_call(
    client: httpx.AsyncClient,
    service_token: Callable[[str], str],
    mint: Callable[..., str],
) -> None:
    studio = await client.post(
        "/internal/v1/completions", json=BODY, headers=bearer(service_token("studio"))
    )
    user = await client.post(
        "/internal/v1/completions", json=BODY, headers=bearer(mint(role="admin"))
    )
    anonymous = await client.post("/internal/v1/completions", json=BODY)

    assert (studio.status_code, studio.json()["error"]["code"]) == (403, "forbidden")
    assert (user.status_code, user.json()["error"]["code"]) == (403, "forbidden")
    assert (anonymous.status_code, anonymous.json()["error"]["code"]) == (401, "unauthenticated")


async def test_tenant_without_runtime_license_is_denied_before_any_provider_call(
    make_client: Callable[..., httpx.AsyncClient],
    core: FakeCore,
    service_token: Callable[[str], str],
) -> None:
    core.entitlements[TENANT] = "revoked"
    core.providers["openai.test"] = lambda _: httpx.Response(500)

    async with make_client(live=("openai",)) as client:
        response = await client.post(
            "/internal/v1/completions",
            json=BODY | {"provider": "openai", "model": "gpt-test"},
            headers=bearer(service_token("runtime")),
        )

    assert response.status_code == 403
    assert response.json()["error"]["code"] == "module_not_licensed"
    assert response.json()["error"]["details"] == [
        {"field": "provider.outcome", "issue": "not_processed"}
    ]
    assert core.provider_requests == []


async def test_licensing_outage_fails_closed(
    client: httpx.AsyncClient, core: FakeCore, service_token: Callable[[str], str]
) -> None:
    core.licensing_status = 500

    response = await client.post(
        "/internal/v1/completions", json=BODY, headers=bearer(service_token("runtime"))
    )

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "dependency_unavailable"


async def test_disabled_live_provider_is_not_configured(
    client: httpx.AsyncClient, service_token: Callable[[str], str]
) -> None:
    response = await client.post(
        "/internal/v1/completions",
        json=BODY | {"provider": "openai", "model": "gpt-test"},
        headers=bearer(service_token("runtime")),
    )

    assert response.status_code == 422
    assert response.json()["error"]["details"][:2] == [
        {"field": "provider.error", "issue": "not_configured"},
        {"field": "provider.outcome", "issue": "not_processed"},
    ]


async def test_live_provider_errors_are_normalized_with_retry_hints(
    make_client: Callable[..., httpx.AsyncClient],
    core: FakeCore,
    service_token: Callable[[str], str],
) -> None:
    core.providers["openai.test"] = lambda _: httpx.Response(
        503,
        json={"error": {"code": "server_overloaded", "message": "synthetic"}},
        headers={"retry-after": "3", "x-request-id": "req_9"},
    )

    async with make_client(live=("openai",)) as client:
        response = await client.post(
            "/internal/v1/completions",
            json=BODY | {"provider": "openai", "model": "gpt-test"},
            headers=bearer(service_token("runtime")),
        )

    assert response.status_code == 502
    assert response.headers["retry-after"] == "3"
    assert response.json()["error"]["code"] == "dependency_unavailable"
    assert response.json()["error"]["details"] == [
        {"field": "provider.error", "issue": "overloaded"},
        {"field": "provider.outcome", "issue": "not_processed"},
        {"field": "provider.retryable", "issue": "true"},
        {"field": "provider.status", "issue": "503"},
        {"field": "provider.request_id", "issue": "req_9"},
        {"field": "provider.provider_code", "issue": "server_overloaded"},
    ]
    assert len(core.provider_requests) == 1
    assert core.provider_requests[0].headers["authorization"] == "Bearer sk-synthetic-openai"


async def test_lists_configured_providers(
    make_client: Callable[..., httpx.AsyncClient], service_token: Callable[[str], str]
) -> None:
    async with make_client(live=("openai", "anthropic")) as client:
        response = await client.get(
            "/internal/v1/providers", headers=bearer(service_token("runtime"))
        )

    assert response.json() == {
        "items": [
            {"name": "anthropic", "simulated": False},
            {"name": "local", "simulated": True},
            {"name": "openai", "simulated": False},
        ]
    }


async def test_rejects_malformed_conversations(
    client: httpx.AsyncClient, service_token: Callable[[str], str]
) -> None:
    response = await client.post(
        "/internal/v1/completions",
        json=BODY | {"messages": [{"role": "tool", "text": "orphan"}]},
        headers=bearer(service_token("runtime")),
    )

    assert response.status_code == 422
    assert response.json()["error"]["code"] == "validation_failed"


async def test_health_reflects_identity(client: httpx.AsyncClient, core: FakeCore) -> None:
    live = await client.get("/health/live")
    ready = await client.get("/health/ready")
    core.identity_up = False
    not_ready = await client.get("/health/ready")

    assert (live.status_code, live.json()) == (200, {"status": "ok"})
    assert ready.json() == {"status": "ready", "checks": {"identity": "ok"}}
    assert (not_ready.status_code, not_ready.json()["checks"]) == (503, {"identity": "failed"})
