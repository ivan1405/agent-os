"""Auth, licensing and validation at the HTTP edge; these requests never reach the database."""

from collections.abc import AsyncIterator, Callable
from datetime import datetime
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import create_async_engine

from tests.conftest import TENANT_A, VIEWER_A, FakeLicensing, build_test_app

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
