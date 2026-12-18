from collections.abc import AsyncIterator, Callable
from datetime import datetime

import httpx
import pytest
from agentos_auth import ServiceTokenProvider
from jsonschema import Draft202012Validator
from sqlalchemy.ext.asyncio import create_async_engine

from agentos_finops.adapters.exports import (
    HttpUsageExport,
    SourceNotLicensedError,
    SourceUnavailableError,
)
from tests.conftest import (
    NOW,
    TENANT_A,
    TENANT_B,
    FakeLicensing,
    build_test_app,
    export_record,
    usage_data,
    usage_page,
    usage_page_schema,
)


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


async def test_export_client_follows_the_export_contract_with_a_service_token() -> None:
    seen: list[httpx.Request] = []
    first = usage_page(
        [export_record(usage_data("claude_code:u-1", kind="claude_code"), 5)],
        boundary=6,
        next_cursor="c2",
    )
    second = usage_page(
        [export_record(usage_data("claude_code:u-2", kind="claude_code", output=None), 6)],
        boundary=6,
        complete=False,
    )
    contract = Draft202012Validator(usage_page_schema())
    contract.validate(first)
    contract.validate(second)
    client = _export_client(
        [httpx.Response(200, json=first), httpx.Response(200, json=second)], seen
    )
    pages = [
        p
        async for p in client.pages(
            TENANT_A, datetime.fromisoformat("2026-12-01T00:00:00+00:00"), NOW, "4"
        )
    ]
    assert [[item["usage_id"] for item in p.items] for p in pages] == [
        ["claude_code:u-1"],
        ["claude_code:u-2"],
    ]
    assert [
        (p.boundary, p.next_cursor, p.coverage_complete, p.coverage_reasons) for p in pages
    ] == [
        ("6", "c2", True, ()),
        ("6", None, False, ("last_import_failed",)),
    ]
    assert pages[0].as_of == datetime.fromisoformat("2026-12-18T12:00:00+00:00")
    assert seen[0].url.path == f"/internal/v1/tenants/{TENANT_A}/usage"
    assert dict(seen[0].url.params) == {
        "occurred_from": "2026-12-01T00:00:00+00:00",
        "occurred_to": "2026-12-18T12:00:00+00:00",
        "limit": "2",
        "since_boundary": "4",
    }
    assert dict(seen[1].url.params) == {**dict(seen[0].url.params), "cursor": "c2"}
    assert {request.headers["authorization"] for request in seen} == {"Bearer svc-token"}


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (httpx.Response(404), "http_404"),
        (httpx.Response(200, json={"items": "nope"}), "invalid_response"),
        (httpx.Response(200, text="not json"), "invalid_response"),
        (
            httpx.Response(
                200,
                json={
                    **usage_page([], boundary=1),
                    "snapshot": {"boundary": "-1", "as_of": "2026-12-18T12:00:00Z"},
                },
            ),
            "invalid_response",
        ),
        (
            httpx.Response(
                200, json={**usage_page([], boundary=1), "coverage": {"complete": "yes"}}
            ),
            "invalid_response",
        ),
    ],
)
async def test_export_failures_become_safe_reason_codes(
    response: httpx.Response, reason: str
) -> None:
    client = _export_client([response], [])
    with pytest.raises(SourceUnavailableError, match=f"^{reason}$"):
        async for _ in client.pages(TENANT_B, NOW, NOW):
            pass


@pytest.mark.parametrize(
    ("response", "error", "reason"),
    [
        (
            httpx.Response(
                403,
                json={
                    "error": {
                        "code": "module_not_licensed",
                        "message": "Synthetic.",
                        "correlation_id": "c-1",
                    }
                },
            ),
            SourceNotLicensedError,
            "module_not_licensed",
        ),
        (
            httpx.Response(
                403,
                json={
                    "error": {"code": "forbidden", "message": "Synthetic.", "correlation_id": "c-1"}
                },
            ),
            SourceUnavailableError,
            "http_403",
        ),
        (httpx.Response(403, text="not json"), SourceUnavailableError, "http_403"),
        (
            httpx.Response(
                503,
                json={
                    "error": {
                        "code": "dependency_unavailable",
                        "message": "Synthetic.",
                        "correlation_id": "c-1",
                    }
                },
            ),
            SourceUnavailableError,
            "http_503",
        ),
    ],
)
async def test_only_module_not_licensed_marks_a_source_not_licensed(
    response: httpx.Response, error: type[Exception], reason: str
) -> None:
    client = _export_client([response], [])
    with pytest.raises(error, match=f"^{reason}$"):
        async for _ in client.pages(TENANT_B, NOW, NOW):
            pass
