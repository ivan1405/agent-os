"""Projections, metrics, filters, drill-down, tenant isolation, licensing and backfill."""

from collections.abc import Callable
from datetime import datetime
from typing import Any

import httpx
import pytest
from agentos_messaging import EventEnvelope
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_observability.adapters.licensing import EntitlementGate
from agentos_observability.adapters.tables import dead_letters, usage_records
from agentos_observability.application.backfill import BackfillRunner
from agentos_observability.application.projections import Projector
from tests.conftest import (
    ADMIN_B,
    AGENT_1,
    AGENT_2,
    TENANT_A,
    TENANT_B,
    VIEWER_A,
    FakeExport,
    FakeLicensing,
    run_event,
    session_event,
    usage_data,
    usage_event,
)

pytestmark = pytest.mark.integration
BASE = "/api/v1/observability"
WINDOW = {"from": "2026-12-10T00:00:00Z", "until": "2026-12-13T00:00:00Z"}
NO_RUNS = {
    "runs": 0,
    "succeeded": 0,
    "failed": 0,
    "cancelled": 0,
    "timed_out": 0,
    "success_rate": None,
    "success_rate_denominator": 0,
    "p95_latency_ms": None,
    "latency_samples": 0,
}


def tokens(input_uncached: int = 0, cache_read: int = 0, output: int = 0) -> dict[str, int]:
    return {
        "input_uncached": input_uncached,
        "cache_read": cache_read,
        "cache_write": 0,
        "output": output,
        "reasoning": 0,
    }


@pytest.fixture
def projector(engine: AsyncEngine, gate: EntitlementGate, clock: list[datetime]) -> Projector:
    return Projector(engine, gate, lambda: clock[0])


@pytest.fixture(autouse=True)
def licensed(licensing: FakeLicensing) -> None:
    licensing.statuses[TENANT_A] = "active"
    licensing.statuses[TENANT_B] = "active"


def dataset() -> list[EventEnvelope]:
    return [
        run_event(run_id="run-1", started_at="2026-12-10T09:00:00Z", duration_ms=2000),
        run_event(run_id="run-2", started_at="2026-12-10T10:00:00Z", duration_ms=1000),
        run_event(
            run_id="run-3",
            status="failed",
            started_at="2026-12-11T09:00:00Z",
            duration_ms=3000,
            agent_id=AGENT_2,
        ),
        run_event(
            run_id="run-4",
            status="timed_out",
            started_at="2026-12-11T10:00:00Z",
            duration_ms=30000,
            agent_id=AGENT_2,
            usage_ids=[],
        ),
        run_event(
            run_id="run-5",
            status="cancelled",
            started_at="2026-12-11T11:00:00Z",
            duration_ms=500,
            usage_ids=[],
        ),
        usage_event(usage_id="native:run-1:step-1", run_id="run-1"),
        usage_event(
            usage_id="native:run-3:step-1",
            run_id="run-3",
            agent_id=AGENT_2,
            provider="openai",
            model="gpt-5",
            input_uncached=400,
            output=100,
            occurred_at="2026-12-11T09:00:01Z",
        ),
        usage_event(
            producer="ingestion",
            usage_id="claude_code:sess-1:msg-1",
            kind="claude_code",
            session_id="claude_code:sess-1",
            agent_id=None,
            input_uncached=2000,
            cache_read=5000,
            output=300,
            occurred_at="2026-12-11T08:00:00Z",
        ),
        session_event(revision=1, message_count=12, usage_record_count=2),
        session_event(revision=2, message_count=14, usage_record_count=1),
        run_event(
            TENANT_B,
            run_id="run-1",
            status="failed",
            started_at="2026-12-10T09:30:00Z",
            duration_ms=700,
            usage_ids=[],
        ),
        usage_event(
            TENANT_B,
            usage_id="native:run-1:step-1",
            run_id="run-1",
            input_uncached=10,
            output=5,
            occurred_at="2026-12-10T09:30:01Z",
        ),
    ]


async def seed(projector: Projector) -> list[EventEnvelope]:
    events = dataset()
    assert [await projector.handle(event) for event in events] == ["stored"] * 12
    return events


async def get(
    api: httpx.AsyncClient, path: str, headers: dict[str, str], **params: Any
) -> dict[str, Any]:
    response = await api.get(f"{BASE}{path}", headers=headers, params=params)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def ids(
    api: httpx.AsyncClient, path: str, headers: dict[str, str], key: str, **params: Any
) -> list[str]:
    return [item[key] for item in (await get(api, path, headers, **params))["items"]]


async def test_overview_reports_rates_and_p95_with_denominators_and_freshness(
    api: httpx.AsyncClient, projector: Projector, headers: Callable[..., dict[str, str]]
) -> None:
    await seed(projector)
    body = await get(api, "/overview", headers(), **WINDOW)
    assert body["window"] == {"from": "2026-12-10T00:00:00Z", "until": "2026-12-13T00:00:00Z"}
    assert body["runs"] == {
        "runs": 5,
        "succeeded": 2,
        "failed": 1,
        "cancelled": 1,
        "timed_out": 1,
        "success_rate": "0.5000",
        "success_rate_denominator": 4,
        "p95_latency_ms": 30000,
        "latency_samples": 5,
    }
    assert body["usage"] == {
        "records": 3,
        "simulated_records": 0,
        "incomplete_records": 0,
        "tokens": tokens(3400, 5000, 650),
    }
    assert body["sessions"] == {"sessions": 1, "messages": 14}
    assert [
        (s["source"], s["state"], s["records_in_window"], s["first_event_at"])
        for s in body["sources"]
    ] == [
        ("native", "active", 7, "2026-12-10T09:00:00Z"),
        ("claude_code", "active", 2, "2026-12-11T08:00:00Z"),
        ("codex", "no_telemetry", 0, None),
        ("copilot", "no_telemetry", 0, None),
    ]
    assert body["freshness"] == {
        "as_of": "2026-12-18T12:00:00Z",
        "consumer_last_seen_at": None,
        "last_received_at": "2026-12-18T12:00:00Z",
        "partial": False,
        "skipped_days_pending": 0,
    }
    default = await get(api, "/overview", headers())
    assert default["window"] == {"from": "2026-11-18T12:00:00Z", "until": "2026-12-18T12:00:00Z"}
    assert default["runs"]["runs"] == 5
    other = await get(api, "/overview", headers(user=ADMIN_B, tenant=TENANT_B), **WINDOW)
    assert other["runs"] == {
        **NO_RUNS,
        "runs": 1,
        "failed": 1,
        "success_rate": "0.0000",
        "success_rate_denominator": 1,
        "p95_latency_ms": 700,
        "latency_samples": 1,
    }
    assert other["usage"]["tokens"] == tokens(10, 0, 5)


async def test_missing_telemetry_is_distinct_from_zero_activity(
    api: httpx.AsyncClient, projector: Projector, headers: Callable[..., dict[str, str]]
) -> None:
    empty = await get(api, "/overview", headers(), **WINDOW)
    assert [(s["source"], s["state"]) for s in empty["sources"]] == [
        ("native", "no_telemetry"),
        ("claude_code", "no_telemetry"),
        ("codex", "no_telemetry"),
        ("copilot", "no_telemetry"),
    ]
    assert (empty["runs"], empty["freshness"]["last_received_at"]) == (NO_RUNS, None)

    await seed(projector)
    idle = await get(
        api,
        "/overview",
        headers(),
        **{"from": "2026-12-14T00:00:00Z", "until": "2026-12-15T00:00:00Z"},
    )
    assert idle["runs"] == NO_RUNS
    assert [(s["source"], s["state"], s["records_in_window"]) for s in idle["sources"]] == [
        ("native", "idle", 0),
        ("claude_code", "idle", 0),
        ("codex", "no_telemetry", 0),
        ("copilot", "no_telemetry", 0),
    ]
    before = await get(
        api,
        "/overview",
        headers(),
        **{"from": "2026-11-01T00:00:00Z", "until": "2026-11-02T00:00:00Z"},
    )
    assert [s["state"] for s in before["sources"]] == ["no_telemetry"] * 4
    codex = await get(api, "/overview", headers(), source="codex", **WINDOW)
    assert [(s["source"], s["state"]) for s in codex["sources"]] == [("codex", "no_telemetry")]
    assert codex["runs"] == NO_RUNS


async def test_trends_mark_buckets_and_drill_down_to_usage_records(
    api: httpx.AsyncClient, projector: Projector, headers: Callable[..., dict[str, str]]
) -> None:
    await seed(projector)
    body = await get(
        api,
        "/trends",
        headers(),
        **{"from": "2026-12-08T00:00:00Z", "until": "2026-12-13T00:00:00Z"},
    )
    buckets = body["buckets"]
    assert (body["interval"], body["time_zone"]) == ("day", "UTC")
    assert [b["start"] for b in buckets] == [
        "2026-12-08T00:00:00Z",
        "2026-12-09T00:00:00Z",
        "2026-12-10T00:00:00Z",
        "2026-12-11T00:00:00Z",
        "2026-12-12T00:00:00Z",
    ]
    assert [b["state"] for b in buckets] == [
        "no_telemetry",
        "no_telemetry",
        "observed",
        "observed",
        "observed",
    ]
    assert [
        (
            b["runs"]["runs"],
            b["runs"]["success_rate"],
            b["runs"]["success_rate_denominator"],
            b["runs"]["p95_latency_ms"],
            b["usage"]["records"],
            b["sessions"]["sessions"],
        )
        for b in buckets
    ] == [
        (0, None, 0, None, 0, 0),
        (0, None, 0, None, 0, 0),
        (2, "1.0000", 2, 2000, 1, 0),
        (3, "0.0000", 2, 30000, 2, 1),
        (0, None, 0, None, 0, 0),
    ]
    drilldown = buckets[3]["drilldown"]
    assert drilldown == {"from": "2026-12-11T00:00:00+00:00", "until": "2026-12-12T00:00:00+00:00"}
    assert await ids(api, "/usage-records", headers(), "usage_id", **drilldown) == [
        "native:run-3:step-1",
        "claude_code:sess-1:msg-1",
    ]
    hourly = await get(api, "/trends", headers(), interval="hour", **WINDOW)
    assert len(hourly["buckets"]) == 72
    assert [(b["start"], b["runs"]["runs"]) for b in hourly["buckets"] if b["runs"]["runs"]] == [
        ("2026-12-10T09:00:00Z", 1),
        ("2026-12-10T10:00:00Z", 1),
        ("2026-12-11T09:00:00Z", 1),
        ("2026-12-11T10:00:00Z", 1),
        ("2026-12-11T11:00:00Z", 1),
    ]


async def test_breakdowns_carry_their_own_denominators_and_drilldowns(
    api: httpx.AsyncClient, projector: Projector, headers: Callable[..., dict[str, str]]
) -> None:
    await seed(projector)

    async def breakdown(dimension: str) -> list[dict[str, Any]]:
        body = await get(api, "/breakdown", headers(), dimension=dimension, **WINDOW)
        items: list[dict[str, Any]] = body["items"]
        return items

    agents = await breakdown("agent")
    assert [item["key"] for item in agents] == [str(AGENT_1), str(AGENT_2), "unattributed"]
    assert [item["usage"]["records"] for item in agents] == [1, 1, 1]
    assert agents[0]["runs"] == {
        **NO_RUNS,
        "runs": 3,
        "succeeded": 2,
        "cancelled": 1,
        "success_rate": "1.0000",
        "success_rate_denominator": 2,
        "p95_latency_ms": 2000,
        "latency_samples": 3,
    }
    assert agents[1]["runs"] == {
        **NO_RUNS,
        "runs": 2,
        "failed": 1,
        "timed_out": 1,
        "success_rate": "0.0000",
        "success_rate_denominator": 2,
        "p95_latency_ms": 30000,
        "latency_samples": 2,
    }
    assert (agents[2]["runs"], agents[2]["drilldown"]) == (NO_RUNS, None)
    assert await ids(api, "/usage-records", headers(), "usage_id", **agents[0]["drilldown"]) == [
        "native:run-1:step-1"
    ]

    statuses = await breakdown("status")
    assert [(item["key"], item["runs"]["runs"], item["usage"]) for item in statuses] == [
        ("cancelled", 1, None),
        ("failed", 1, None),
        ("succeeded", 2, None),
        ("timed_out", 1, None),
    ]
    assert await ids(api, "/usage-records", headers(), "usage_id", **statuses[1]["drilldown"]) == [
        "native:run-3:step-1"
    ]
    models = await breakdown("model")
    assert [(i["key"], i["usage"]["records"], i["runs"]) for i in models] == [
        ("claude-sonnet-4", 2, None),
        ("gpt-5", 1, None),
    ]
    providers = await breakdown("provider")
    assert [(i["key"], i["usage"]["tokens"]["input_uncached"]) for i in providers] == [
        ("anthropic", 3000),
        ("openai", 400),
    ]
    sources = await breakdown("source")
    assert [(i["key"], i["usage"]["records"], i["runs"]["runs"]) for i in sources] == [
        ("claude_code", 1, 0),
        ("native", 2, 5),
    ]


async def test_filters_select_runs_sessions_and_usage_consistently(
    api: httpx.AsyncClient, projector: Projector, headers: Callable[..., dict[str, str]]
) -> None:
    await seed(projector)
    h = headers()

    async def everything(**params: Any) -> tuple[list[str], list[str], list[str]]:
        return (
            await ids(api, "/runs", h, "run_id", **WINDOW, **params),
            await ids(api, "/sessions", h, "session_id", **WINDOW, **params),
            await ids(api, "/usage-records", h, "usage_id", **WINDOW, **params),
        )

    assert await everything() == (
        ["run-5", "run-4", "run-3", "run-2", "run-1"],
        ["claude_code:sess-1"],
        ["native:run-3:step-1", "claude_code:sess-1:msg-1", "native:run-1:step-1"],
    )
    assert await everything(status="failed") == (["run-3"], [], ["native:run-3:step-1"])
    assert await everything(provider="openai") == (["run-3"], [], ["native:run-3:step-1"])
    assert await everything(model="claude-sonnet-4") == (
        ["run-1"],
        ["claude_code:sess-1"],
        ["claude_code:sess-1:msg-1", "native:run-1:step-1"],
    )
    assert await everything(source="claude_code") == (
        [],
        ["claude_code:sess-1"],
        ["claude_code:sess-1:msg-1"],
    )
    assert await everything(agent_id=str(AGENT_2)) == (
        ["run-4", "run-3"],
        [],
        ["native:run-3:step-1"],
    )
    assert await everything(agent_id=str(AGENT_1), status="succeeded") == (
        ["run-2", "run-1"],
        [],
        ["native:run-1:step-1"],
    )
    narrow = {"from": "2026-12-11T00:00:00Z", "until": "2026-12-11T09:30:00Z"}
    assert await ids(api, "/runs", h, "run_id", **narrow) == ["run-3"]
    assert await ids(api, "/usage-records", h, "usage_id", run_id="run-3", **WINDOW) == [
        "native:run-3:step-1"
    ]
    assert await ids(
        api, "/usage-records", h, "usage_id", session_id="claude_code:sess-1", **WINDOW
    ) == ["claude_code:sess-1:msg-1"]


async def test_details_report_incomplete_telemetry_and_newest_session_revision(
    api: httpx.AsyncClient, projector: Projector, headers: Callable[..., dict[str, str]]
) -> None:
    await seed(projector)
    run = await get(api, "/runs/run-1", headers())
    assert run == {
        "run_id": "run-1",
        "agent_id": str(AGENT_1),
        "agent_version": 1,
        "status": "succeeded",
        "mode": "api",
        "started_at": "2026-12-10T09:00:00Z",
        "finished_at": "2026-12-10T09:00:02Z",
        "duration_ms": 2000,
        "tool_call_count": 0,
        "error_code": None,
        "usage_records_declared": 1,
        "usage": {
            "records": 1,
            "simulated_records": 0,
            "incomplete_records": 0,
            "tokens": tokens(1000, 0, 250),
        },
        "usage_ids": ["native:run-1:step-1"],
        "missing_usage_ids": [],
        "telemetry": "complete",
    }
    missing = await get(api, "/runs/run-2", headers())
    assert (missing["usage"]["records"], missing["missing_usage_ids"], missing["telemetry"]) == (
        0,
        ["native:run-2:step-1"],
        "incomplete",
    )
    session = await get(api, "/sessions/claude_code:sess-1", headers())
    assert session == {
        "session_id": "claude_code:sess-1",
        "source": "claude_code",
        "revision": 2,
        "project_label": "synthetic-project",
        "started_at": "2026-12-11T08:00:00Z",
        "ended_at": "2026-12-11T08:30:00Z",
        "duration_ms": 1_800_000,
        "message_count": 14,
        "usage_record_count": 1,
        "models": ["claude-sonnet-4"],
        "usage": {
            "records": 1,
            "simulated_records": 0,
            "incomplete_records": 0,
            "tokens": tokens(2000, 5000, 300),
        },
        "telemetry": "complete",
    }
    assert await projector.handle(session_event(revision=3, usage_record_count=3)) == "stored"
    assert await projector.handle(session_event(revision=2, message_count=99)) == "stale_revision"
    session = await get(api, "/sessions/claude_code:sess-1", headers())
    assert (session["revision"], session["message_count"], session["telemetry"]) == (
        3,
        12,
        "incomplete",
    )


async def test_projection_is_idempotent_and_tenant_scoped(
    api: httpx.AsyncClient,
    projector: Projector,
    engine: AsyncEngine,
    headers: Callable[..., dict[str, str]],
) -> None:
    events = await seed(projector)
    assert await projector.handle(events[0]) == "duplicate_event"
    assert await projector.handle(events[5]) == "duplicate_event"
    reimport = usage_event(producer="ingestion", usage_id="native:run-1:step-1", run_id="run-1")
    assert await projector.handle(reimport) == "duplicate_record"
    assert await projector.handle(run_event(run_id="run-1", status="failed")) == "duplicate_record"
    assert await projector.handle(usage_event(producer="studio", usage_id="x")) == "rejected"
    broken = EventEnvelope.new(
        "usage.recorded.v1", producer="runtime", tenant_id=TENANT_A, data={"usage_id": "y"}
    )
    assert await projector.handle(broken) == "rejected"
    async with engine.connect() as conn:
        reasons = (await conn.execute(select(dead_letters.c.reason).order_by("reason"))).scalars()
        assert list(reasons) == ["invalid_payload", "unexpected_producer"]
    body = await get(api, "/overview", headers(), **WINDOW)
    assert (body["runs"]["runs"], body["usage"]["records"]) == (5, 3)

    b = headers(user=ADMIN_B, tenant=TENANT_B)
    assert (await get(api, "/runs/run-1", b))["status"] == "failed"
    assert (await get(api, "/runs/run-1", headers()))["status"] == "succeeded"
    for path in ("/runs/run-2", "/sessions/claude_code:sess-1"):
        response = await api.get(f"{BASE}{path}", headers=b)
        assert (response.status_code, response.json()["error"]["code"]) == (404, "not_found")

    page = await get(api, "/runs", headers(), limit=2, **WINDOW)
    assert [i["run_id"] for i in page["items"]] == ["run-5", "run-4"]
    page2 = await get(api, "/runs", headers(), limit=2, cursor=page["next_cursor"], **WINDOW)
    assert [i["run_id"] for i in page2["items"]] == ["run-3", "run-2"]
    page3 = await get(api, "/runs", headers(), limit=2, cursor=page2["next_cursor"], **WINDOW)
    assert ([i["run_id"] for i in page3["items"]], page3["next_cursor"]) == (["run-1"], None)
    for params, who in (
        ({"status": "failed", **WINDOW}, headers()),
        (WINDOW, b),
    ):
        response = await api.get(
            f"{BASE}/runs",
            headers=who,
            params={"limit": 2, "cursor": page["next_cursor"], **params},
        )
        assert (response.status_code, response.json()["error"]["code"]) == (400, "bad_request")


async def test_unlicensed_tenant_is_skipped_backfilled_once_and_revoked(
    api: httpx.AsyncClient,
    projector: Projector,
    engine: AsyncEngine,
    gate: EntitlementGate,
    licensing: FakeLicensing,
    clock: list[datetime],
    headers: Callable[..., dict[str, str]],
) -> None:
    licensing.statuses[TENANT_B] = "none"
    b = headers(user=ADMIN_B, tenant=TENANT_B)
    december = {"from": "2026-12-01T00:00:00Z", "until": "2026-12-18T00:00:00Z"}
    early = [
        run_event(TENANT_B, run_id="run-b1", started_at="2026-12-05T09:59:00Z"),
        usage_event(
            TENANT_B,
            usage_id="native:run-b1:step-1",
            run_id="run-b1",
            occurred_at="2026-12-05T10:00:00Z",
        ),
        session_event(
            TENANT_B,
            session_id="codex:sess-b",
            source="codex",
            started_at="2026-12-06T08:00:00Z",
            ended_at="2026-12-06T08:10:00Z",
            models=("gpt-5",),
        ),
    ]
    assert [await projector.handle(event) for event in early] == ["skipped"] * 3
    response = await api.get(f"{BASE}/overview", headers=b)
    assert (response.status_code, response.json()["error"]["code"]) == (403, "module_not_licensed")
    assert (await get(api, "/overview", headers(), **december))["usage"]["records"] == 0

    licensing.statuses[TENANT_B] = "active"
    coverage = await get(api, "/coverage", b, **december)
    assert [(s["stream"], s["day"], s["reason"], s["events"]) for s in coverage["skipped"]] == [
        ("runs", "2026-12-05", "none", 1),
        ("usage", "2026-12-05", "none", 1),
        ("sessions", "2026-12-06", "none", 1),
    ]
    assert (coverage["freshness"]["partial"], coverage["freshness"]["skipped_days_pending"]) == (
        True,
        2,
    )
    live = usage_event(
        TENANT_B,
        usage_id="native:run-b2:step-1",
        run_id="run-b2",
        occurred_at="2026-12-07T10:00:00Z",
    )
    assert await projector.handle(live) == "stored"

    created = await api.post(f"{BASE}/backfills", headers=b, json=december)
    assert created.status_code == 201, created.text
    job = created.json()
    assert (job["status"], job["window"]) == ("queued", december)
    again = await api.post(f"{BASE}/backfills", headers=b, json=december)
    assert (again.status_code, again.json()["error"]["code"]) == (409, "conflict")
    runtime = FakeExport(
        "runtime",
        {
            TENANT_B: [
                usage_data(
                    "native:run-b1:step-1", run_id="run-b1", occurred_at="2026-12-05T10:00:00Z"
                ),
                usage_data(
                    "native:run-b2:step-1", run_id="run-b2", occurred_at="2026-12-07T10:00:00Z"
                ),
            ]
        },
    )
    ingestion = FakeExport(
        "ingestion",
        {
            TENANT_B: [
                usage_data(
                    "codex:sess-b:msg-1",
                    kind="codex",
                    session_id="codex:sess-b",
                    agent_id=None,
                    provider="openai",
                    model="gpt-5",
                    occurred_at="2026-12-06T08:05:00Z",
                )
            ]
        },
    )
    runner = BackfillRunner(engine, gate, [runtime, ingestion], lambda: clock[0])
    assert await runner.run_pending() == 1
    assert await runner.run_pending() == 0
    assert [request[0] for request in runtime.requests + ingestion.requests] == [TENANT_B] * 2
    done = await get(api, f"/backfills/{job['id']}", b)
    assert (done["status"], done["inserted"], done["duplicates"], done["rejected"]) == (
        "completed",
        2,
        1,
        0,
    )
    assert [
        (s["source"], s["status"], s["inserted"], s["duplicates"]) for s in done["sources"]
    ] == [
        ("runtime", "completed", 1, 1),
        ("ingestion", "completed", 1, 0),
    ]
    coverage = await get(api, "/coverage", b, **december)
    assert [(s["stream"], s["recovered_by"]) for s in coverage["skipped"]] == [
        ("runs", None),
        ("usage", job["id"]),
        ("sessions", None),
    ]
    assert coverage["freshness"]["partial"] is True
    overview = await get(api, "/overview", b, **december)
    assert overview["usage"]["records"] == 3
    assert [(s["source"], s["state"]) for s in overview["sources"]] == [
        ("native", "active"),
        ("claude_code", "no_telemetry"),
        ("codex", "active"),
        ("copilot", "no_telemetry"),
    ]
    trend = await get(
        api, "/trends", b, **{"from": "2026-12-04T00:00:00Z", "until": "2026-12-08T00:00:00Z"}
    )
    assert [bucket["state"] for bucket in trend["buckets"]] == [
        "no_telemetry",
        "partial",
        "partial",
        "observed",
    ]
    replay = usage_event(
        TENANT_B,
        usage_id="native:run-b1:step-1",
        run_id="run-b1",
        occurred_at="2026-12-05T10:00:00Z",
    )
    assert await projector.handle(replay) == "duplicate_record"
    assert (await get(api, "/backfills", headers()))["items"] == []

    licensing.statuses[TENANT_B] = "revoked"
    late = usage_event(
        TENANT_B, usage_id="native:run-b3:step-1", occurred_at="2026-12-17T10:00:00Z"
    )
    assert await projector.handle(late) == "skipped"
    for path in ("/overview", f"/backfills/{job['id']}", "/usage-records"):
        response = await api.get(f"{BASE}{path}", headers=b)
        assert (response.status_code, response.json()["error"]["code"]) == (
            403,
            "module_not_licensed",
        )
    async with engine.connect() as conn:
        kept = (
            await conn.execute(
                select(func.count())
                .select_from(usage_records)
                .where(usage_records.c.tenant_id == TENANT_B)
            )
        ).scalar_one()
    assert kept == 3
    assert (await get(api, "/overview", headers(), **december))["usage"]["records"] == 0


async def test_backfill_requests_are_validated(
    api: httpx.AsyncClient, headers: Callable[..., dict[str, str]]
) -> None:
    future = await api.post(
        f"{BASE}/backfills",
        headers=headers(),
        json={"from": "2026-12-01T00:00:00Z", "until": "2026-12-19T00:00:00Z"},
    )
    assert future.json()["error"]["details"] == [
        {"field": "until", "issue": "until must not be in the future"}
    ]
    viewer = await api.post(
        f"{BASE}/backfills",
        headers=headers(user=VIEWER_A, role="viewer"),
        json={"from": "2026-12-01T00:00:00Z", "until": "2026-12-02T00:00:00Z"},
    )
    assert (viewer.status_code, viewer.json()["error"]["code"]) == (403, "forbidden")
    missing = await api.get(
        f"{BASE}/backfills/00000000-0000-4000-8000-000000000000", headers=headers()
    )
    assert missing.status_code == 404


async def test_usage_with_unreported_token_categories_is_incomplete_telemetry(
    api: httpx.AsyncClient, projector: Projector, headers: Callable[..., dict[str, str]]
) -> None:
    assert await projector.handle(run_event()) == "stored"
    partial: dict[str, Any] = {"usage_id": "native:run-1:step-1", "run_id": "run-1", "output": None}
    assert await projector.handle(usage_event(**partial)) == "stored"
    assert await projector.handle(usage_event(**partial)) == "duplicate_record"
    [record] = (await get(api, "/usage-records", headers(), **WINDOW))["items"]
    assert (record["telemetry"], record["missing_categories"], record["tokens"]) == (
        "incomplete",
        ["output"],
        {
            "input_uncached": 1000,
            "cache_read": 0,
            "cache_write": 0,
            "output": None,
            "reasoning": None,
        },
    )
    usage = (await get(api, "/overview", headers(), **WINDOW))["usage"]
    assert (usage["records"], usage["incomplete_records"], usage["tokens"]["output"]) == (1, 1, 0)
    run = await get(api, "/runs/run-1", headers())
    assert (run["missing_usage_ids"], run["usage"]["incomplete_records"], run["telemetry"]) == (
        [],
        1,
        "incomplete",
    )

    reasoning_only = EventEnvelope.new(
        "usage.recorded.v1",
        producer="runtime",
        tenant_id=TENANT_A,
        data={**usage_data("native:run-9:step-1"), "missing_categories": ["reasoning"]},
    )
    assert await projector.handle(reasoning_only) == "stored"
    incomplete = await get(api, "/usage-records", headers(), telemetry="incomplete", **WINDOW)
    complete = await get(api, "/usage-records", headers(), telemetry="complete", **WINDOW)
    assert [item["usage_id"] for item in incomplete["items"]] == ["native:run-1:step-1"]
    assert [(i["usage_id"], i["missing_categories"]) for i in complete["items"]] == [
        ("native:run-9:step-1", ["reasoning"])
    ]

    # A complete record of the same call upgrades it; a less complete one never downgrades it.
    assert await projector.handle(usage_event(usage_id="native:run-1:step-1", run_id="run-1")) == (
        "stored"
    )
    assert await projector.handle(usage_event(**{**partial, "cache_read": None})) == (
        "duplicate_record"
    )
    run = await get(api, "/runs/run-1", headers())
    assert (
        run["usage"]["incomplete_records"],
        run["usage"]["tokens"]["output"],
        run["telemetry"],
    ) == (
        0,
        250,
        "complete",
    )


async def test_incremental_backfill_resumes_after_the_last_export_boundary(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    gate: EntitlementGate,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
    clock: list[datetime],
) -> None:
    licensing.statuses[TENANT_A] = "active"
    window = {"from": "2026-12-01T00:00:00Z", "until": "2026-12-18T00:00:00Z"}
    codex: dict[str, Any] = {
        "kind": "codex",
        "session_id": "codex:sess-1",
        "agent_id": None,
        "provider": "openai",
        "model": "gpt-5",
    }
    ingestion = FakeExport(
        "ingestion", {TENANT_A: [usage_data("codex:sess-1:m-1", output=None, **codex)]}
    )
    runner = BackfillRunner(engine, gate, [ingestion], lambda: clock[0])

    async def backfill(body: dict[str, str]) -> dict[str, Any]:
        created = await api.post(f"{BASE}/backfills", headers=headers(), json=body)
        assert created.status_code == 201, created.text
        assert await runner.run_pending() == 1
        return await get(api, f"/backfills/{created.json()['id']}", headers())

    def sources(job: dict[str, Any]) -> list[tuple[Any, ...]]:
        return [
            (
                s["source"],
                s["status"],
                s["since_boundary"],
                s["boundary"],
                s["records"],
                s["inserted"],
            )
            for s in job["sources"]
        ]

    first = await backfill(window)
    assert (first["mode"], first["status"]) == ("incremental", "completed")
    assert sources(first) == [("ingestion", "completed", None, "1", 1, 1)]
    ingestion.records[TENANT_A].append(
        usage_data("codex:sess-1:m-2", occurred_at="2026-12-11T09:00:00Z", **codex)
    )
    second = await backfill(window)
    assert sources(second) == [("ingestion", "completed", "1", "2", 1, 1)]
    full = await backfill({**window, "mode": "full"})
    assert (full["mode"], sources(full)) == ("full", [("ingestion", "completed", None, "2", 2, 0)])
    assert [request[3] for request in ingestion.requests] == [None, "1", None]
    usage = (await get(api, "/overview", headers(), **window))["usage"]
    assert (usage["records"], usage["incomplete_records"]) == (2, 1)

    ingestion.complete = False
    gap = await backfill(window)
    assert (gap["status"], gap["error_code"], sources(gap)) == (
        "partial",
        "incomplete_coverage",
        [("ingestion", "incomplete", "2", "2", 0, 0)],
    )
    assert gap["sources"][0]["coverage_reasons"] == ["last_import_failed"]


async def test_a_source_the_tenant_is_not_licensed_for_does_not_make_the_backfill_partial(
    api: httpx.AsyncClient,
    projector: Projector,
    engine: AsyncEngine,
    gate: EntitlementGate,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
    clock: list[datetime],
) -> None:
    window = {"from": "2026-12-01T00:00:00Z", "until": "2026-12-18T00:00:00Z"}
    codex: dict[str, Any] = {
        "kind": "codex",
        "session_id": "codex:sess-1",
        "agent_id": None,
        "provider": "openai",
        "model": "gpt-5",
    }
    licensing.statuses[TENANT_A] = "none"
    assert await projector.handle(usage_event(usage_id="codex:sess-1:m-1", **codex)) == "skipped"
    licensing.statuses[TENANT_A] = "active"
    runtime = FakeExport("runtime", not_licensed=True)
    ingestion = FakeExport("ingestion", {TENANT_A: [usage_data("codex:sess-1:m-1", **codex)]})
    runner = BackfillRunner(engine, gate, [runtime, ingestion], lambda: clock[0])

    async def backfill() -> dict[str, Any]:
        created = await api.post(f"{BASE}/backfills", headers=headers(), json=window)
        assert created.status_code == 201, created.text
        assert await runner.run_pending() == 1
        return await get(api, f"/backfills/{created.json()['id']}", headers())

    def sources(job: dict[str, Any]) -> list[tuple[Any, ...]]:
        return [
            (s["source"], s["status"], s["error"], s["coverage_reasons"]) for s in job["sources"]
        ]

    job = await backfill()
    assert (job["status"], job["error_code"], job["inserted"]) == ("completed", None, 1)
    assert sources(job) == [
        ("runtime", "not_licensed", "module_not_licensed", ["source_not_licensed:runtime"]),
        ("ingestion", "completed", None, []),
    ]
    coverage = await get(api, "/coverage", headers(), **window)
    assert [(s["stream"], s["recovered_by"]) for s in coverage["skipped"]] == [("usage", job["id"])]

    runtime.not_licensed, runtime.fail = False, "http_503"
    outage = await backfill()
    assert (outage["status"], outage["error_code"]) == ("partial", "incomplete_coverage")
    assert sources(outage)[0] == ("runtime", "unavailable", "http_503", [])


def attribution(
    session_ids: list[str], agent_id: str | None, producer: str = "ingestion"
) -> EventEnvelope:
    return EventEnvelope.new(
        "usage.attributed.v1",
        producer=producer,
        tenant_id=TENANT_A,
        data={"source": "claude_code", "session_ids": session_ids, "agent_id": agent_id},
    )


async def test_attribution_moves_imported_usage_to_the_sessions_agent(
    api: httpx.AsyncClient, projector: Projector, headers: Callable[..., dict[str, str]]
) -> None:
    await seed(projector)
    moved = attribution(["claude_code:sess-1"], str(AGENT_2))
    assert await projector.handle(moved) == "applied"
    assert await projector.handle(moved) == "duplicate_event"
    assert await projector.handle(attribution(["claude_code:sess-1"], str(AGENT_2))) == "ignored"
    forged = attribution(["claude_code:sess-1"], str(AGENT_1), producer="runtime")
    assert await projector.handle(forged) == "rejected"

    records = await get(api, "/usage-records", headers(), **WINDOW)
    assert {item["usage_id"]: item["agent_id"] for item in records["items"]} == {
        "native:run-1:step-1": str(AGENT_1),
        "native:run-3:step-1": str(AGENT_2),
        "claude_code:sess-1:msg-1": str(AGENT_2),
    }
    assert await ids(
        api, "/usage-records", headers(), "usage_id", agent_id=str(AGENT_2), **WINDOW
    ) == [
        "native:run-3:step-1",
        "claude_code:sess-1:msg-1",
    ]
