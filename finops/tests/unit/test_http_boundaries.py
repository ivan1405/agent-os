from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Any

import httpx
import pytest
from agentos_auth import ServiceTokenProvider
from sqlalchemy.ext.asyncio import create_async_engine

from agentos_finops.adapters.exports import HttpUsageExport, SourceUnavailableError
from tests.conftest import NOW, TENANT_A, TENANT_B, FakeLicensing, build_test_app, usage_data


@pytest.fixture
async def offline_api(
    services_http: httpx.AsyncClient, clock: list[datetime]
) -> AsyncIterator[httpx.AsyncClient]:
    """The app with a database that is never reached: auth must reject before any query."""
    engine = create_async_engine("postgresql+psycopg://nobody:none@127.0.0.1:9/none")
    app = build_test_app(engine, services_http, clock)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://finops"
    ) as client:
        yield client
    await engine.dispose()


async def test_liveness_needs_no_dependencies(offline_api: httpx.AsyncClient) -> None:
    response = await offline_api.get("/health/live")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


async def test_unauthenticated_request_is_rejected(offline_api: httpx.AsyncClient) -> None:
    response = await offline_api.get("/api/v1/finops/summary")
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "unauthenticated"


async def test_unlicensed_tenant_is_denied(
    offline_api: httpx.AsyncClient,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
) -> None:
    licensing.statuses[TENANT_A] = "revoked"
    response = await offline_api.get("/api/v1/finops/summary", headers=headers())
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "module_not_licensed"


async def test_licensing_outage_fails_closed(
    offline_api: httpx.AsyncClient,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
) -> None:
    licensing.fail = True
    response = await offline_api.get("/api/v1/finops/budgets", headers=headers())
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "dependency_unavailable"


async def test_viewer_cannot_change_prices(
    offline_api: httpx.AsyncClient,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
) -> None:
    licensing.statuses[TENANT_A] = "active"
    response = await offline_api.post(
        "/api/v1/finops/price-versions", headers=headers(role="viewer"), json={}
    )
    assert response.status_code == 403
    assert response.json()["error"]["code"] == "forbidden"


def _export_client(responses: list[httpx.Response], seen: list[httpx.Request]) -> HttpUsageExport:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/internal/v1/service-tokens":
            return httpx.Response(200, json={"access_token": "svc-token", "expires_in": 300})
        seen.append(request)
        return responses.pop(0)

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    tokens = ServiceTokenProvider("http://identity:8000", "finops", "finops-secret", http)
    return HttpUsageExport("ingestion", "http://ingestion:8000", tokens, http, page_size=2)


async def test_export_client_follows_cursors_with_a_service_token() -> None:
    seen: list[httpx.Request] = []
    page: dict[str, Any] = {"snapshot_at": "2026-12-18T12:00:00Z", "available_from": None}
    client = _export_client(
        [
            httpx.Response(200, json={**page, "items": [usage_data("u-1")], "next_cursor": "c2"}),
            httpx.Response(200, json={**page, "items": [usage_data("u-2")], "next_cursor": None}),
        ],
        seen,
    )
    pages = [
        p
        async for p in client.pages(
            TENANT_A, datetime.fromisoformat("2026-12-01T00:00:00+00:00"), NOW
        )
    ]
    assert [[item["usage_id"] for item in p.items] for p in pages] == [["u-1"], ["u-2"]]
    assert pages[0].snapshot_at == datetime.fromisoformat("2026-12-18T12:00:00+00:00")
    assert seen[0].url.path == f"/internal/v1/usage-exports/{TENANT_A}"
    assert seen[0].url.params["limit"] == "2"
    assert "cursor" not in seen[0].url.params
    assert seen[1].url.params["cursor"] == "c2"
    assert {request.headers["authorization"] for request in seen} == {"Bearer svc-token"}


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (httpx.Response(404), "http_404"),
        (httpx.Response(200, json={"items": "nope"}), "invalid_response"),
        (httpx.Response(200, text="not json"), "invalid_response"),
    ],
)
async def test_export_failures_become_safe_reason_codes(
    response: httpx.Response, reason: str
) -> None:
    client = _export_client([response], [])
    with pytest.raises(SourceUnavailableError, match=f"^{reason}$"):
        async for _ in client.pages(TENANT_B, NOW, NOW):
            pass
