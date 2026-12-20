"""Brief section 9 cost arithmetic and workflow 4 (licensed FinOps after usage exists)."""

import asyncio
from collections.abc import Callable
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

import httpx
import pytest
from agentos_messaging import EventEnvelope
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_finops.adapters.licensing import EntitlementGate, LicensingUnavailableError
from agentos_finops.adapters.tables import backfills, cost_lines, dead_letters, skipped_periods
from agentos_finops.application.backfill import BackfillRunner
from agentos_finops.application.ingest import LicenseConsumer, UsageConsumer
from tests.conftest import (
    ADMIN_A,
    ADMIN_B,
    TENANT_A,
    TENANT_B,
    VIEWER_A,
    FakeExport,
    FakeLicensing,
    usage_data,
    usage_event,
)
from tests.integration.helpers import (
    DECEMBER,
    SONNET_V1,
    create_price,
    december_summary,
    get_json,
)

pytestmark = pytest.mark.integration
USAGE_ID = "native:run-0001:step-1"
FOUR_THOUSANDTHS = [
    {"currency": "USD", "estimated": "0.004", "provider_reported": "0", "total": "0.004"}
]
BACKFILL_WINDOW = {"from": "2026-12-01T00:00:00Z", "until": "2026-12-18T00:00:00Z"}


async def _lines(engine: AsyncEngine, tenant_id: UUID) -> list[tuple[str, Decimal | None, str]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            select(cost_lines.c.usage_id, cost_lines.c.amount, cost_lines.c.ingested_via)
            .where(cost_lines.c.tenant_id == tenant_id)
            .order_by(cost_lines.c.usage_id)
        )
        return [(row.usage_id, row.amount, row.ingested_via) for row in rows]


async def test_live_usage_costs_exactly_four_thousandths(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    gate: EntitlementGate,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
    clock: list[datetime],
) -> None:
    licensing.statuses[TENANT_A] = "active"
    version = await create_price(api, headers())
    assert version["rate_version"] == SONNET_V1
    assert version["rates"] == {
        "input_uncached": "2",
        "cache_read": None,
        "cache_write": None,
        "output": "8",
    }
    consumer = UsageConsumer(engine, gate, lambda: clock[0])
    assert await consumer.handle(usage_event()) == "stored"

    summary = await december_summary(api, headers())
    assert summary["totals"]["costs"] == FOUR_THOUSANDTHS
    assert summary["totals"]["records"] == 1
    assert summary["totals"]["tokens"] == {
        "input_uncached": 1000,
        "cache_read": 0,
        "cache_write": 0,
        "output": 250,
    }
    line = await get_json(api, f"/cost-lines/{USAGE_ID}", headers())
    assert (line["basis"], line["amount"], line["currency"]) == ("estimated", "0.004", "USD")
    assert line["rate_version"] == SONNET_V1
    assert line["price_version_id"] == version["id"]
    assert line["components"] == {"input_uncached": "0.002", "output": "0.002"}
    assert line["ingested_via"] == "live"
    assert await _lines(engine, TENANT_A) == [(USAGE_ID, Decimal("0.004000000000"), "live")]


async def test_concurrent_replay_reimport_and_backfill_keep_the_total(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    gate: EntitlementGate,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
    clock: list[datetime],
) -> None:
    licensing.statuses[TENANT_A] = "active"
    await create_price(api, headers())
    consumer = UsageConsumer(engine, gate, lambda: clock[0])
    live = usage_event()
    reimport = usage_event(producer="ingestion")
    assert reimport.id != live.id
    exports = [
        FakeExport("ingestion", {TENANT_A: [usage_data()]}),
        FakeExport("runtime", {TENANT_A: [usage_data()]}),
    ]
    runner = BackfillRunner(engine, gate, exports, lambda: clock[0])
    response = await api.post("/api/v1/finops/backfills", headers=headers(), json=BACKFILL_WINDOW)
    assert response.status_code == 202, response.text
    claimed = await runner.claim_next()
    assert claimed == UUID(response.json()["id"])

    outcomes = await asyncio.gather(
        consumer.handle(live),
        consumer.handle(live),
        consumer.handle(reimport),
        runner.run(claimed),
        consumer.handle(reimport),
    )
    assert outcomes[3] == "completed"
    assert sorted(outcomes[:3] + outcomes[4:]).count("duplicate_event") == 2
    summary = await december_summary(api, headers())
    assert summary["totals"]["costs"] == FOUR_THOUSANDTHS
    assert summary["totals"]["records"] == 1
    job = await get_json(api, f"/backfills/{claimed}", headers())
    assert job["inserted"] + job["duplicates"] == 2

    response = await api.post(
        "/api/v1/finops/backfills", headers=headers(), json={**BACKFILL_WINDOW, "mode": "full"}
    )
    assert await runner.run_pending() == 1
    again = await get_json(api, f"/backfills/{response.json()['id']}", headers())
    assert (again["status"], again["inserted"], again["duplicates"]) == ("completed", 0, 2)
    assert (await december_summary(api, headers()))["totals"]["costs"] == FOUR_THOUSANDTHS
    assert len(await _lines(engine, TENANT_A)) == 1


async def test_enable_after_usage_backfill_once_other_tenant_locked_then_revoke(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    gate: EntitlementGate,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
    clock: list[datetime],
) -> None:
    consumer = UsageConsumer(engine, gate, lambda: clock[0])
    tenant_b_usage = "native:run-b:step-1"
    # Usage exists for both tenants before either has FinOps: the consumer skips, never blocks.
    assert await consumer.handle(usage_event(TENANT_A)) == "skipped"
    assert await consumer.handle(usage_event(TENANT_B, usage_id=tenant_b_usage)) == "skipped"
    assert await _lines(engine, TENANT_A) == []

    licensing.statuses[TENANT_A] = "active"
    await create_price(api, headers())
    coverage = await get_json(api, "/coverage", headers(), **BACKFILL_WINDOW)
    assert [
        (d["day"], d["reason"], d["events"], d["recovered_by"]) for d in coverage["skipped_days"]
    ] == [("2026-12-10", "none", 1, None)]
    assert coverage["freshness"]["partial"] is True
    assert coverage["freshness"]["skipped_days_pending"] == 1

    b_headers = headers(user=ADMIN_B, tenant=TENANT_B)
    for method, path in (("GET", "/summary"), ("POST", "/backfills"), ("GET", "/coverage")):
        denied = await api.request(
            method, f"/api/v1/finops{path}", headers=b_headers, json=BACKFILL_WINDOW
        )
        assert denied.status_code == 403
        assert denied.json()["error"]["code"] == "module_not_licensed"

    ingestion = FakeExport(
        "ingestion",
        {TENANT_A: [usage_data()], TENANT_B: [usage_data(tenant_b_usage)]},
    )
    runtime = FakeExport("runtime", {TENANT_A: [usage_data()]})
    runner = BackfillRunner(engine, gate, [ingestion, runtime], lambda: clock[0])
    response = await api.post("/api/v1/finops/backfills", headers=headers(), json=BACKFILL_WINDOW)
    assert response.status_code == 202
    assert response.json()["status"] == "queued"
    assert await runner.run_pending() == 1
    job = await get_json(api, f"/backfills/{response.json()['id']}", headers())
    assert (job["status"], job["inserted"], job["duplicates"], job["error_code"]) == (
        "completed",
        1,
        1,
        None,
    )
    assert [(s["source"], s["status"], s["records"]) for s in job["sources"]] == [
        ("ingestion", "completed", 1),
        ("runtime", "completed", 1),
    ]
    assert {request[0] for request in ingestion.requests + runtime.requests} == {TENANT_A}
    summary = await december_summary(api, headers())
    assert summary["totals"]["costs"] == FOUR_THOUSANDTHS
    assert summary["freshness"]["partial"] is False
    coverage = await get_json(api, "/coverage", headers(), **BACKFILL_WINDOW)
    assert coverage["skipped_days"][0]["recovered_by"] == job["id"]
    assert await _lines(engine, TENANT_B) == []

    # Revocation takes effect on the next request and the next event; data is kept.
    licensing.statuses[TENANT_A] = "revoked"
    denied = await api.get("/api/v1/finops/summary", headers=headers())
    assert (denied.status_code, denied.json()["error"]["code"]) == (403, "module_not_licensed")
    later = usage_event(usage_id="native:run-0002:step-1", occurred_at="2026-12-15T10:00:00Z")
    assert await consumer.handle(later) == "skipped"
    assert await _lines(engine, TENANT_A) == [(USAGE_ID, Decimal("0.004000000000"), "backfill")]

    licensing.statuses[TENANT_A] = "active"
    assert (await december_summary(api, headers()))["totals"]["costs"] == FOUR_THOUSANDTHS
    coverage = await get_json(api, "/coverage", headers(), **BACKFILL_WINDOW)
    assert [
        (d["day"], d["reason"], d["recovered_by"] is None) for d in coverage["skipped_days"]
    ] == [
        ("2026-12-15", "revoked", True),
        ("2026-12-10", "none", False),
    ]


async def test_backfill_reports_incomplete_coverage_and_stops_without_license(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    gate: EntitlementGate,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
    clock: list[datetime],
) -> None:
    licensing.statuses[TENANT_A] = "active"
    consumer = UsageConsumer(engine, gate, lambda: clock[0])
    licensing.statuses[TENANT_A] = "none"
    assert await consumer.handle(usage_event()) == "skipped"
    licensing.statuses[TENANT_A] = "active"
    ingestion = FakeExport("ingestion", {TENANT_A: [usage_data()]}, complete=False)
    runtime = FakeExport("runtime", fail="unreachable")
    runner = BackfillRunner(engine, gate, [ingestion, runtime], lambda: clock[0])
    first = await api.post("/api/v1/finops/backfills", headers=headers(), json=BACKFILL_WINDOW)
    conflict = await api.post("/api/v1/finops/backfills", headers=headers(), json=BACKFILL_WINDOW)
    assert conflict.status_code == 409
    await runner.run_pending()
    job = await get_json(api, f"/backfills/{first.json()['id']}", headers())
    assert (job["status"], job["error_code"], job["inserted"]) == (
        "partial",
        "incomplete_coverage",
        1,
    )
    assert [(s["source"], s["status"], s["error"]) for s in job["sources"]] == [
        ("ingestion", "incomplete", None),
        ("runtime", "unavailable", "unreachable"),
    ]
    assert (job["sources"][0]["coverage_complete"], job["sources"][0]["coverage_reasons"]) == (
        False,
        ["last_import_failed"],
    )
    summary = await december_summary(api, headers())
    assert summary["freshness"]["partial"] is True
    assert summary["freshness"]["missing_sources"] == ["ingestion", "runtime"]
    assert summary["freshness"]["skipped_days_pending"] == 1

    second = await api.post("/api/v1/finops/backfills", headers=headers(), json=BACKFILL_WINDOW)
    claimed = await runner.claim_next()
    licensing.statuses[TENANT_A] = "suspended"
    assert claimed is not None
    assert await runner.run(claimed) == "cancelled"
    licensing.statuses[TENANT_A] = "active"
    job = await get_json(api, f"/backfills/{second.json()['id']}", headers())
    assert (job["status"], job["error_code"]) == ("cancelled", "module_not_licensed")


async def test_license_revocation_event_cancels_queued_backfills(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
    clock: list[datetime],
) -> None:
    licensing.statuses[TENANT_A] = "active"
    queued = await api.post("/api/v1/finops/backfills", headers=headers(), json=BACKFILL_WINDOW)
    consumer = LicenseConsumer(engine, lambda: clock[0])
    event = EventEnvelope.new(
        "license.changed.v1",
        producer="licensing",
        tenant_id=TENANT_A,
        data={
            "grant_id": "f0000000-0000-4000-8000-000000000001",
            "entitlement": "finops",
            "status": "revoked",
            "valid_from": "2026-12-01T00:00:00Z",
            "valid_until": None,
            "changed_by": "operator",
        },
    )
    assert await consumer.handle(event) == "applied"
    assert await consumer.handle(event) == "duplicate_event"
    other = EventEnvelope.new(
        "license.changed.v1",
        producer="licensing",
        tenant_id=TENANT_A,
        data={**event.data, "entitlement": "observability", "status": "active"},
    )
    assert await consumer.handle(other) == "ignored"
    job = await get_json(api, f"/backfills/{queued.json()['id']}", headers())
    assert (job["status"], job["error_code"]) == ("cancelled", "module_not_licensed")
    coverage = await get_json(api, "/coverage", headers())
    assert coverage["last_license_event"]["status"] == "revoked"
    async with engine.connect() as conn:
        statuses = (await conn.execute(select(backfills.c.status))).scalars().all()
    assert statuses == ["cancelled"]


async def test_licensing_outage_and_bad_events_never_block_the_consumer(
    engine: AsyncEngine,
    gate: EntitlementGate,
    licensing: FakeLicensing,
    clock: list[datetime],
) -> None:
    consumer = UsageConsumer(engine, gate, lambda: clock[0])
    licensing.fail = True
    event = usage_event()
    with pytest.raises(LicensingUnavailableError):
        await consumer.handle(event)
    await consumer.on_dead_letter(event, LicensingUnavailableError("HTTPStatusError"))
    licensing.fail = False
    licensing.statuses[TENANT_A] = "active"
    assert await consumer.handle(event) == "duplicate_event"

    bad = EventEnvelope.new(
        "usage.recorded.v1", producer="runtime", tenant_id=TENANT_A, data={"usage_id": "x"}
    )
    assert await consumer.handle(bad) == "rejected"
    foreign = usage_event(producer="registry", usage_id="native:run-9:step-1")
    assert await consumer.handle(foreign) == "rejected"
    async with engine.connect() as conn:
        skipped = (
            await conn.execute(select(skipped_periods.c.reason, skipped_periods.c.events))
        ).all()
        reasons = (
            (await conn.execute(select(dead_letters.c.reason).order_by(dead_letters.c.reason)))
            .scalars()
            .all()
        )
        lines = (await conn.execute(select(func.count()).select_from(cost_lines))).scalar_one()
    assert [tuple(row) for row in skipped] == [("licensing_unavailable", 1)]
    assert reasons == ["invalid_payload", "unexpected_producer"]
    assert lines == 0


async def test_incremental_backfill_reads_only_usage_recorded_after_the_last_boundary(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    gate: EntitlementGate,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
    clock: list[datetime],
) -> None:
    licensing.statuses[TENANT_A] = "active"
    await create_price(api, headers())
    ingestion = FakeExport("ingestion", {TENANT_A: [usage_data()]})
    runtime = FakeExport("runtime", {TENANT_A: []})
    runner = BackfillRunner(engine, gate, [ingestion, runtime], lambda: clock[0])

    async def backfill(body: dict[str, str]) -> dict[str, Any]:
        response = await api.post("/api/v1/finops/backfills", headers=headers(), json=body)
        assert response.status_code == 202, response.text
        assert await runner.run_pending() == 1
        return await get_json(api, f"/backfills/{response.json()['id']}", headers())

    def sources(job: dict[str, Any]) -> list[tuple[Any, ...]]:
        return [
            (s["source"], s["since_boundary"], s["boundary"], s["records"], s["inserted"])
            for s in job["sources"]
        ]

    first = await backfill(BACKFILL_WINDOW)
    assert (first["mode"], first["status"]) == ("incremental", "completed")
    assert sources(first) == [("ingestion", None, "1", 1, 1), ("runtime", None, "0", 0, 0)]

    ingestion.records[TENANT_A].append(
        usage_data("native:run-0002:step-1", occurred_at="2026-12-11T09:00:00Z")
    )
    second = await backfill(BACKFILL_WINDOW)
    assert sources(second) == [("ingestion", "1", "2", 1, 1), ("runtime", "0", "0", 0, 0)]
    assert [request[3] for request in ingestion.requests] == [None, "1"]

    narrower = await backfill({"from": "2026-12-10T00:00:00Z", "until": "2026-12-12T00:00:00Z"})
    assert sources(narrower)[0] == ("ingestion", "2", "2", 0, 0)
    wider = await backfill({"from": "2026-11-01T00:00:00Z", "until": "2026-12-18T00:00:00Z"})
    assert sources(wider)[0] == ("ingestion", None, "2", 2, 0)
    full = await backfill({**BACKFILL_WINDOW, "mode": "full"})
    assert (full["mode"], sources(full)[0]) == ("full", ("ingestion", None, "2", 2, 0))
    summary = await december_summary(api, headers())
    assert [cost["total"] for cost in summary["totals"]["costs"]] == ["0.008"]


async def test_a_source_the_tenant_is_not_licensed_for_does_not_make_the_backfill_partial(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    gate: EntitlementGate,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
    clock: list[datetime],
) -> None:
    consumer = UsageConsumer(engine, gate, lambda: clock[0])
    assert await consumer.handle(usage_event(producer="ingestion")) == "skipped"
    licensing.statuses[TENANT_A] = "active"
    await create_price(api, headers())
    ingestion = FakeExport("ingestion", {TENANT_A: [usage_data()]})
    runtime = FakeExport("runtime", not_licensed=True)
    runner = BackfillRunner(engine, gate, [ingestion, runtime], lambda: clock[0])

    async def backfill() -> dict[str, Any]:
        body = {**BACKFILL_WINDOW, "mode": "full"}
        response = await api.post("/api/v1/finops/backfills", headers=headers(), json=body)
        assert response.status_code == 202, response.text
        assert await runner.run_pending() == 1
        return await get_json(api, f"/backfills/{response.json()['id']}", headers())

    def sources(job: dict[str, Any]) -> list[tuple[Any, ...]]:
        return [
            (s["source"], s["status"], s["error"], s["coverage_reasons"]) for s in job["sources"]
        ]

    job = await backfill()
    assert (job["status"], job["error_code"], job["inserted"]) == ("completed", None, 1)
    assert sources(job) == [
        ("ingestion", "completed", None, []),
        ("runtime", "not_licensed", "module_not_licensed", ["source_not_licensed:runtime"]),
    ]
    summary = await december_summary(api, headers())
    assert summary["freshness"]["skipped_days_pending"] == 0
    assert [cost["total"] for cost in summary["totals"]["costs"]] == ["0.004"]

    runtime.not_licensed, runtime.fail = False, "http_503"
    outage = await backfill()
    assert (outage["status"], outage["error_code"], outage["duplicates"]) == (
        "partial",
        "incomplete_coverage",
        1,
    )
    assert sources(outage)[1] == ("runtime", "unavailable", "http_503", [])

    ingestion.not_licensed, runtime.not_licensed = True, True
    nothing = await backfill()
    assert (nothing["status"], nothing["error_code"], nothing["inserted"]) == ("completed", None, 0)
    assert [s["status"] for s in nothing["sources"]] == ["not_licensed", "not_licensed"]


async def test_only_my_activity_filters_usage_by_importer_within_the_tenant(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    gate: EntitlementGate,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
    clock: list[datetime],
) -> None:
    licensing.statuses[TENANT_A] = licensing.statuses[TENANT_B] = "active"
    consumer = UsageConsumer(engine, gate, lambda: clock[0])
    events = [
        usage_event(usage_id="native:run-0001:step-1"),
        usage_event(producer="ingestion", usage_id="cc:a", kind="claude_code"),
        usage_event(producer="ingestion", usage_id="cx:b", kind="codex", imported_by=VIEWER_A),
        usage_event(
            TENANT_B, "ingestion", usage_id="cc:a", kind="claude_code", imported_by=ADMIN_A
        ),
    ]
    for event in events:
        assert await consumer.handle(event) == "stored"
    # A redelivery that names the importer attributes the line stored without one.
    later = usage_event(
        producer="ingestion", usage_id="cc:a", kind="claude_code", imported_by=ADMIN_A
    )
    assert await consumer.handle(later) == "duplicate_usage"

    async def records(user: UUID, tenant: UUID, **params: str) -> int:
        summary = await get_json(api, "/summary", headers(user, tenant), **DECEMBER, **params)
        return int(summary["totals"]["records"])

    assert await records(ADMIN_A, TENANT_A) == 3
    assert await records(ADMIN_A, TENANT_A, imported_by="me") == 1
    assert await records(VIEWER_A, TENANT_A, imported_by="me") == 1
    assert await records(ADMIN_B, TENANT_B, imported_by="me") == 0
    lines = await get_json(
        api, "/cost-lines", headers(VIEWER_A, TENANT_A), **DECEMBER, imported_by="me"
    )
    assert [line["usage_id"] for line in lines["items"]] == ["cx:b"]
    rejected = await api.get(
        "/api/v1/finops/summary", headers=headers(), params={"imported_by": str(ADMIN_A)}
    )
    assert rejected.status_code == 422
