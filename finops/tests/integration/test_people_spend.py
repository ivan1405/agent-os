"""Spend by team and person over time: attribution from importer or run initiator, people-to-
team assignments, admin-only per-person views and the platform per-tenant view."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_finops.adapters.licensing import EntitlementGate
from agentos_finops.application.ingest import UsageConsumer
from tests.conftest import (
    ADMIN_A,
    ADMIN_B,
    AGENT_1,
    AGENT_2,
    TENANT_A,
    TENANT_B,
    VIEWER_A,
    FakeLicensing,
    usage_event,
)
from tests.integration.helpers import DECEMBER, create_price, get_json

pytestmark = pytest.mark.integration


@pytest.fixture
async def spend(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    gate: EntitlementGate,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
    clock: list[datetime],
) -> None:
    licensing.statuses[TENANT_A] = licensing.statuses[TENANT_B] = "active"
    await create_price(api, headers())
    await create_price(api, headers(ADMIN_B, TENANT_B))
    consumer = UsageConsumer(engine, gate, lambda: clock[0])
    events = [
        usage_event(
            usage_id="native:r1:s1", occurred_at="2026-12-01T09:00:00Z", initiated_by=ADMIN_A
        ),
        usage_event(
            usage_id="native:r2:s1",
            occurred_at="2026-12-08T09:00:00Z",
            agent_id=AGENT_2,
            output=500,
            initiated_by=VIEWER_A,
        ),
        usage_event(
            producer="ingestion",
            usage_id="cc:a",
            kind="claude_code",
            agent_id=None,
            occurred_at="2026-12-09T09:00:00Z",
            imported_by=VIEWER_A,
        ),
        usage_event(
            producer="ingestion",
            usage_id="cx:b",
            kind="codex",
            agent_id=None,
            occurred_at="2026-12-15T09:00:00Z",
        ),
        usage_event(TENANT_B, usage_id="native:r1:s1", initiated_by=ADMIN_B),
    ]
    for event in events:
        assert await consumer.handle(event) == "stored"
    put = await api.put(
        f"/api/v1/finops/allocations/{AGENT_1}", headers=headers(), json={"team": "platform"}
    )
    assert put.status_code == 200, put.text
    put = await api.put(
        f"/api/v1/finops/member-teams/{VIEWER_A}", headers=headers(), json={"team": "growth"}
    )
    assert put.status_code == 200, put.text


def _usd(group: dict[str, Any]) -> str:
    return str(group["costs"][0]["total"]) if group["costs"] else "0"


@pytest.mark.usefixtures("spend")
async def test_team_spend_splits_by_the_people_behind_it(
    api: httpx.AsyncClient, headers: Callable[..., dict[str, str]]
) -> None:
    body = await get_json(
        api, "/breakdown", headers(), **DECEMBER, dimension="team", split="person"
    )
    teams = {
        item["key"]: (_usd(item), {sub["key"]: _usd(sub) for sub in item["splits"]})
        for item in body["items"]
    }
    assert teams == {
        "growth": ("0.01", {str(VIEWER_A): "0.01"}),
        "platform": ("0.004", {str(ADMIN_A): "0.004"}),
        "unassigned": ("0.004", {"unattributed": "0.004"}),
    }
    growth = await get_json(api, "/summary", headers(), **DECEMBER, team="growth")
    assert growth["totals"]["records"] == 2
    mine = await get_json(api, "/summary", headers(), **DECEMBER, person=str(VIEWER_A))
    assert mine["totals"]["records"] == 2
    nobody = await get_json(api, "/summary", headers(), **DECEMBER, person="unattributed")
    assert nobody["totals"]["records"] == 1


@pytest.mark.usefixtures("spend")
async def test_assistants_keep_historical_usage_with_team_person_and_tool(
    api: httpx.AsyncClient, headers: Callable[..., dict[str, str]]
) -> None:
    body = await get_json(
        api,
        "/breakdown",
        headers(),
        **DECEMBER,
        dimension="team",
        split="source",
        assistants_only="true",
    )
    assert {
        item["key"]: {sub["key"]: _usd(sub) for sub in item["splits"]} for item in body["items"]
    } == {"growth": {"claude_code": "0.004"}, "unassigned": {"codex": "0.004"}}
    person = await get_json(
        api, "/summary", headers(), **DECEMBER, person=str(VIEWER_A), assistants_only="true"
    )
    assert person["totals"]["records"] == 1


@pytest.mark.usefixtures("spend")
async def test_weekly_series_ranks_teams_and_folds_the_rest(
    api: httpx.AsyncClient, headers: Callable[..., dict[str, str]]
) -> None:
    body = await get_json(
        api, "/series", headers(), **DECEMBER, granularity="week", dimension="team", top=1
    )
    assert body["currency"] == "USD"
    assert body["periods"] == [
        "2026-11-30",
        "2026-12-07",
        "2026-12-14",
        "2026-12-21",
        "2026-12-28",
    ]
    [growth] = body["series"]
    assert (growth["key"], growth["total"], growth["records"]) == ("growth", "0.01", 2)
    assert [point["amount"] for point in growth["points"]] == ["0", "0.01", "0", "0", "0"]
    assert body["other"]["total"] == "0.008"
    assert [point["records"] for point in body["other"]["points"]] == [1, 0, 1, 0, 0]
    assert body["other_groups"] == 2
    monthly = await get_json(api, "/series", headers(), **DECEMBER, granularity="month")
    assert monthly["periods"] == ["2026-12-01"]
    assert [(group["key"], group["total"]) for group in monthly["series"]] == [("total", "0.018")]


@pytest.mark.usefixtures("spend")
async def test_per_person_spend_is_for_admins_only(
    api: httpx.AsyncClient, headers: Callable[..., dict[str, str]]
) -> None:
    viewer = headers(VIEWER_A, role="viewer")
    for path, params in [
        ("/breakdown", {"dimension": "person"}),
        ("/breakdown", {"dimension": "team", "split": "person"}),
        ("/series", {"dimension": "person"}),
        ("/summary", {"person": str(VIEWER_A)}),
        ("/member-teams", {}),
    ]:
        response = await api.get(f"/api/v1/finops{path}", headers=viewer, params=params)
        assert response.status_code == 403, (path, params)
    teams = await get_json(api, "/breakdown", viewer, **DECEMBER, dimension="team")
    assert [item["key"] for item in teams["items"]] == ["growth", "platform", "unassigned"]
    assigned = await get_json(api, "/member-teams", headers())
    assert [(item["user_id"], item["team"]) for item in assigned["items"]] == [
        (str(VIEWER_A), "growth")
    ]


@pytest.mark.usefixtures("spend")
async def test_platform_operators_see_spend_per_tenant(
    api: httpx.AsyncClient, headers: Callable[..., dict[str, str]]
) -> None:
    denied = await api.get("/api/v1/finops/platform/tenants", headers=headers(), params=DECEMBER)
    assert denied.status_code == 403
    body = await get_json(
        api, "/platform/tenants", headers(tenant=None, role=None, operator=True), **DECEMBER
    )
    assert [(item["key"], item["records"], _usd(item)) for item in body["items"]] == [
        (str(TENANT_A), 4, "0.018"),
        (str(TENANT_B), 1, "0.004"),
    ]
