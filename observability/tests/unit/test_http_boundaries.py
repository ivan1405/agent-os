"""Auth, licensing and validation at the HTTP edge; these requests never reach the database."""

from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Any

import httpx
import pytest
from agentos_auth import ServiceTokenProvider
from jsonschema import Draft202012Validator
from sqlalchemy.ext.asyncio import create_async_engine

from agentos_observability.adapters.exports import (
    HttpUsageExport,
    SourceNotLicensedError,
    SourceUnavailableError,
)
from tests.conftest import (
    NOW,
    TENANT_A,
    VIEWER_A,
    FakeLicensing,
    build_test_app,
    export_record,
    usage_data,
    usage_page,
    usage_page_schema,
)

OVERVIEW = "/api/v1/observability/overview"


@pytest.fixture
async def api(
    services_http: httpx.AsyncClient, clock: list[datetime]
) -> AsyncIterator[httpx.AsyncClient]:
    engine = create_async_engine("postgresql+psycopg://nobody:none@127.0.0.1:9/none")
    app = build_test_app(engine, services_http, clock)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://observability"
    ) as client:
        yield client
    await engine.dispose()


def error(response: httpx.Response) -> tuple[int, str]:
    body: dict[str, Any] = response.json()
    return response.status_code, body["error"]["code"]


async def test_liveness_needs_no_dependencies(api: httpx.AsyncClient) -> None:
    assert (await api.get("/health/live")).status_code == 200


async def test_requests_without_a_token_are_unauthenticated(api: httpx.AsyncClient) -> None:
    assert error(await api.get(OVERVIEW)) == (401, "unauthenticated")


async def test_unlicensed_and_unavailable_licensing_fail_closed(
    api: httpx.AsyncClient, headers: Callable[..., dict[str, str]], licensing: FakeLicensing
) -> None:
    assert error(await api.get(OVERVIEW, headers=headers())) == (403, "module_not_licensed")
    licensing.statuses[TENANT_A] = "revoked"
    assert error(await api.get(OVERVIEW, headers=headers())) == (403, "module_not_licensed")
    licensing.fail = True
    assert error(await api.get(OVERVIEW, headers=headers())) == (503, "dependency_unavailable")


async def test_backfill_needs_an_admin(
    api: httpx.AsyncClient, headers: Callable[..., dict[str, str]], licensing: FakeLicensing
) -> None:
    licensing.statuses[TENANT_A] = "active"
    response = await api.post(
        "/api/v1/observability/backfills",
        headers=headers(user=VIEWER_A, role="viewer"),
        json={"from": "2026-12-01T00:00:00Z", "until": "2026-12-02T00:00:00Z"},
    )
    assert error(response) == (403, "forbidden")


@pytest.mark.parametrize(
    ("params", "field", "issue"),
    [
        ({"from": "2026-12-01T00:00:00Z"}, "from", "from and until must be given together"),
        (
            {"from": "2026-12-02T00:00:00Z", "until": "2026-12-01T00:00:00Z"},
            "until",
            "until must be after from",
        ),
        (
            {"from": "2025-01-01T00:00:00Z", "until": "2026-12-01T00:00:00Z"},
            "until",
            "the window may span at most 400 days",
        ),
    ],
)
async def test_window_validation(
    api: httpx.AsyncClient,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
    params: dict[str, str],
    field: str,
    issue: str,
) -> None:
    licensing.statuses[TENANT_A] = "active"
    response = await api.get(OVERVIEW, headers=headers(), params=params)
    assert error(response) == (422, "validation_failed")
    assert response.json()["error"]["details"] == [{"field": field, "issue": issue}]


async def test_too_many_trend_buckets_and_forged_cursors_are_rejected(
    api: httpx.AsyncClient, headers: Callable[..., dict[str, str]], licensing: FakeLicensing
) -> None:
    licensing.statuses[TENANT_A] = "active"
    response = await api.get(
        "/api/v1/observability/trends",
        headers=headers(),
        params={
            "from": "2026-01-01T00:00:00Z",
            "until": "2026-12-01T00:00:00Z",
            "interval": "hour",
        },
    )
    assert error(response) == (422, "validation_failed")
    assert response.json()["error"]["details"] == [
        {"field": "interval", "issue": "at most 1000 buckets; use a coarser interval"}
    ]
    forged = await api.get(
        "/api/v1/observability/runs", headers=headers(), params={"cursor": "abc"}
    )
    assert error(forged) == (400, "bad_request")


async def test_export_client_follows_the_export_contract_with_a_service_token() -> None:
    record = export_record(
        usage_data("codex:sess-1:m-1", kind="codex", session_id="codex:sess-1", agent_id=None), 3
    )
    bodies = [
        usage_page([record], boundary=4, next_cursor="c2"),
        usage_page([], boundary=4, complete=False),
    ]
    contract = Draft202012Validator(usage_page_schema())
    for body in bodies:
        contract.validate(body)
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/internal/v1/service-tokens":
            return httpx.Response(200, json={"access_token": "svc-token", "expires_in": 300})
        seen.append(request)
        return httpx.Response(200, json=bodies.pop(0))

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        tokens = ServiceTokenProvider(
            "http://identity:8000", "observability", "observability-secret", http
        )
        client = HttpUsageExport("ingestion", "http://ingestion:8000", tokens, http, page_size=5000)
        start = datetime.fromisoformat("2026-12-01T00:00:00+00:00")
        pages = [page async for page in client.pages(TENANT_A, start, NOW)]
    assert [(len(p.items), p.boundary, p.coverage_complete, p.coverage_reasons) for p in pages] == [
        (1, "4", True, ()),
        (0, "4", False, ("last_import_failed",)),
    ]
    assert pages[0].items[0]["missing_categories"] == []
    assert seen[0].url.path == f"/internal/v1/tenants/{TENANT_A}/usage"
    assert dict(seen[0].url.params) == {
        "occurred_from": "2026-12-01T00:00:00+00:00",
        "occurred_to": "2026-12-18T12:00:00+00:00",
        "limit": "1000",
    }
    assert dict(seen[1].url.params) == {**dict(seen[0].url.params), "cursor": "c2"}
    assert {request.headers["authorization"] for request in seen} == {"Bearer svc-token"}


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
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/internal/v1/service-tokens":
            return httpx.Response(200, json={"access_token": "svc-token", "expires_in": 300})
        return response

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
        tokens = ServiceTokenProvider(
            "http://identity:8000", "observability", "observability-secret", http
        )
        client = HttpUsageExport("runtime", "http://runtime:8000", tokens, http)
        with pytest.raises(error, match=f"^{reason}$"):
            async for _ in client.pages(TENANT_A, NOW, NOW):
                pass
