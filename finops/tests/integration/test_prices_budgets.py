"""Price changes, audited repricing, unknown rates, budgets, breakdowns and drill-down."""

from collections.abc import Callable
from datetime import datetime

import httpx
import pytest
from agentos_messaging import EventEnvelope
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_finops.adapters.licensing import EntitlementGate
from agentos_finops.application.ingest import UsageConsumer
from tests.conftest import (
    ADMIN_B,
    AGENT_1,
    AGENT_2,
    TENANT_A,
    TENANT_B,
    VIEWER_A,
    FakeLicensing,
    usage_event,
)
from tests.integration.helpers import DECEMBER, SONNET_V1, create_price, december_summary, get_json

pytestmark = pytest.mark.integration
SONNET_DEC = "anthropic/claude-sonnet-4@2026-12-01#r1"


@pytest.fixture
def consumer(engine: AsyncEngine, gate: EntitlementGate, clock: list[datetime]) -> UsageConsumer:
    return UsageConsumer(engine, gate, lambda: clock[0])


@pytest.fixture(autouse=True)
def licensed(licensing: FakeLicensing) -> None:
    licensing.statuses[TENANT_A] = "active"
    licensing.statuses[TENANT_B] = "active"


async def test_price_change_keeps_applied_version_until_audited_repricing(
    api: httpx.AsyncClient,
    consumer: UsageConsumer,
    headers: Callable[..., dict[str, str]],
) -> None:
    await create_price(api, headers())
    first = "native:run-0001:step-1"
    assert await consumer.handle(usage_event(usage_id=first)) == "stored"
    december = await create_price(
        api,
        headers(),
        {"input_uncached": "3", "output": "12"},
        effective_from="2026-12-01T00:00:00Z",
    )
    assert december["rate_version"] == SONNET_DEC
    second = "native:run-0002:step-1"
    assert (
        await consumer.handle(usage_event(usage_id=second, occurred_at="2026-12-12T09:00:00Z"))
        == "stored"
    )

    line = await get_json(api, f"/cost-lines/{first}", headers())
    assert (line["amount"], line["rate_version"], line["history"]) == ("0.004", SONNET_V1, [])
    line = await get_json(api, f"/cost-lines/{second}", headers())
    assert (line["amount"], line["rate_version"]) == ("0.006", SONNET_DEC)
    assert (await december_summary(api, headers()))["totals"]["costs"][0]["total"] == "0.01"

    response = await api.post(
        "/api/v1/finops/repricings",
        headers=headers(),
        json={**DECEMBER, "reason": "December list price applies to the whole month"},
    )
    assert response.status_code == 201, response.text
    audit = response.json()
    assert (audit["examined"], audit["changed"]) == (2, 1)
    assert audit["totals"] == {
        "currencies": {"USD": {"before": "0.01", "after": "0.012"}},
        "missing_rate_records": {"before": 0, "after": 0},
        "missing_token_records": {"before": 0, "after": 0},
    }
    line = await get_json(api, f"/cost-lines/{first}", headers())
    assert (line["amount"], line["rate_version"], line["repricing_id"]) == (
        "0.006",
        SONNET_DEC,
        audit["id"],
    )
    assert [
        (
            h["old_amount"],
            h["old_rate_version"],
            h["new_amount"],
            h["new_rate_version"],
            h["reason"],
        )
        for h in line["history"]
    ] == [
        ("0.004", SONNET_V1, "0.006", SONNET_DEC, "December list price applies to the whole month")
    ]
    changes = await get_json(api, f"/repricings/{audit['id']}/changes", headers())
    assert [(c["usage_id"], c["old_amount"], c["new_amount"]) for c in changes["items"]] == [
        (first, "0.004", "0.006")
    ]
    assert (await december_summary(api, headers()))["totals"]["costs"][0]["total"] == "0.012"

    again = await api.post(
        "/api/v1/finops/repricings",
        headers=headers(),
        json={**DECEMBER, "reason": "No-op check"},
    )
    assert (again.json()["examined"], again.json()["changed"]) == (2, 0)
    correction = await create_price(
        api,
        headers(),
        {"input_uncached": "3", "output": "12"},
        effective_from="2026-12-01T00:00:00Z",
    )
    assert (correction["revision"], correction["rate_version"]) == (
        2,
        "anthropic/claude-sonnet-4@2026-12-01#r2",
    )
    versions = await get_json(api, "/price-versions", headers(), model="claude-sonnet-4")
    assert [v["rate_version"] for v in versions["items"]] == [
        "anthropic/claude-sonnet-4@2026-12-01#r2",
        SONNET_DEC,
        SONNET_V1,
    ]


async def test_unknown_rates_are_counted_not_guessed_until_priced(
    api: httpx.AsyncClient,
    consumer: UsageConsumer,
    headers: Callable[..., dict[str, str]],
) -> None:
    await create_price(api, headers())
    await consumer.handle(usage_event(usage_id="u-unknown-model", model="claude-next"))
    await consumer.handle(usage_event(usage_id="u-cache", cache_read=4000, cache_write=2000))
    summary = await december_summary(api, headers())
    assert summary["totals"]["costs"] == []
    assert (summary["totals"]["records"], summary["totals"]["missing_rate_records"]) == (2, 2)
    reasons = await get_json(api, "/cost-lines", headers(), basis="unpriced", **DECEMBER)
    assert sorted((i["usage_id"], i["unpriced_reason"]) for i in reasons["items"]) == [
        ("u-cache", "no_rate:cache_read"),
        ("u-unknown-model", "no_price_version"),
    ]

    await create_price(
        api,
        headers(),
        {"input_uncached": "2", "cache_read": "0.2", "cache_write": "2.5", "output": "8"},
        effective_from="2026-12-01T00:00:00Z",
    )
    response = await api.post(
        "/api/v1/finops/repricings",
        headers=headers(),
        json={
            **DECEMBER,
            "provider": "anthropic",
            "model": "claude-sonnet-4",
            "reason": "Cache rates",
        },
    )
    assert response.json()["changed"] == 1
    line = await get_json(api, "/cost-lines/u-cache", headers())
    assert (line["basis"], line["amount"]) == ("estimated", "0.0098")
    assert line["components"] == {
        "input_uncached": "0.002",
        "cache_read": "0.0008",
        "cache_write": "0.005",
        "output": "0.002",
    }
    summary = await december_summary(api, headers())
    assert summary["totals"]["costs"][0]["total"] == "0.0098"
    assert summary["totals"]["missing_rate_records"] == 1


async def test_unreported_token_categories_are_never_priced_as_zero(
    api: httpx.AsyncClient,
    consumer: UsageConsumer,
    headers: Callable[..., dict[str, str]],
) -> None:
    await create_price(api, headers())

    def partial(**tokens: None) -> EventEnvelope:
        return usage_event(producer="ingestion", usage_id="u-partial", **tokens)

    assert await consumer.handle(partial(cache_read=None, cache_write=None)) == "stored"
    assert await consumer.handle(partial(cache_read=None, cache_write=None)) == "duplicate_usage"
    line = await get_json(api, "/cost-lines/u-partial", headers())
    assert (line["basis"], line["amount"], line["currency"], line["unpriced_reason"]) == (
        "unpriced",
        None,
        None,
        "missing_tokens:cache_read,cache_write",
    )
    assert line["missing_categories"] == ["cache_read", "cache_write"]
    assert line["tokens"] == {
        "input_uncached": 1000,
        "cache_read": None,
        "cache_write": None,
        "output": 250,
        "reasoning": None,
    }
    totals = (await december_summary(api, headers()))["totals"]
    assert (
        totals["records"],
        totals["missing_token_records"],
        totals["missing_rate_records"],
        totals["costs"],
    ) == (1, 1, 0, [])

    response = await api.post(
        "/api/v1/finops/repricings",
        headers=headers(),
        json={**DECEMBER, "reason": "Unreported categories stay unpriced"},
    )
    audit = response.json()
    assert (response.status_code, audit["examined"], audit["changed"]) == (201, 1, 0)
    assert audit["totals"] == {
        "currencies": {},
        "missing_rate_records": {"before": 0, "after": 0},
        "missing_token_records": {"before": 1, "after": 1},
    }

    # A complete record of the same call upgrades the line; a less complete one never downgrades it.
    assert await consumer.handle(usage_event(usage_id="u-partial")) == "stored"
    assert await consumer.handle(partial(output=None)) == "duplicate_usage"
    line = await get_json(api, "/cost-lines/u-partial", headers())
    assert (line["basis"], line["amount"], line["unpriced_reason"], line["missing_categories"]) == (
        "estimated",
        "0.004",
        None,
        [],
    )
    totals = (await december_summary(api, headers()))["totals"]
    assert (totals["records"], totals["missing_token_records"], totals["costs"][0]["total"]) == (
        1,
        0,
        "0.004",
    )


async def test_provider_reported_cost_is_kept_apart_from_estimates(
    api: httpx.AsyncClient,
    consumer: UsageConsumer,
    headers: Callable[..., dict[str, str]],
) -> None:
    await create_price(api, headers())
    await consumer.handle(usage_event(usage_id="u-estimated"))
    await consumer.handle(usage_event(usage_id="u-reported", provider_reported_cost="0.0123"))
    summary = await december_summary(api, headers())
    assert summary["totals"]["costs"] == [
        {"currency": "USD", "estimated": "0.004", "provider_reported": "0.0123", "total": "0.0163"}
    ]
    assert (
        summary["totals"]["estimated_records"],
        summary["totals"]["provider_reported_records"],
    ) == (1, 1)
    assert "not invoices" in summary["notice"]


async def test_monthly_budgets_warn_at_thresholds_and_never_block(
    api: httpx.AsyncClient,
    consumer: UsageConsumer,
    headers: Callable[..., dict[str, str]],
) -> None:
    await create_price(api, headers())
    created = await api.post(
        "/api/v1/finops/budgets",
        headers=headers(),
        json={"name": "Workspace", "monthly_limit": "0.01"},
    )
    assert created.status_code == 201, created.text
    budget = created.json()
    assert (budget["enforcement"], budget["thresholds"], budget["current"]["spend"]) == (
        "advisory",
        [50, 80, 100],
        "0",
    )
    team = await api.post(
        "/api/v1/finops/budgets",
        headers=headers(),
        json={"name": "Platform", "scope": "team", "scope_value": "platform", "monthly_limit": "1"},
    )
    assert team.status_code == 201
    assign = await api.put(
        f"/api/v1/finops/allocations/{AGENT_1}", headers=headers(), json={"team": "platform"}
    )
    assert assign.status_code == 200

    assert await consumer.handle(usage_event(usage_id="u-1")) == "stored"
    current = (await get_json(api, f"/budgets/{budget['id']}", headers()))["current"]
    assert (current["spend"], current["utilization_percent"], current["crossed_thresholds"]) == (
        "0.004",
        "40",
        [],
    )
    assert await consumer.handle(usage_event(usage_id="u-2", agent_id=AGENT_2)) == "stored"
    assert await consumer.handle(usage_event(usage_id="u-3", agent_id=AGENT_2)) == "stored"
    listing = await get_json(api, "/budgets", headers(), month="2026-12")
    by_name = {item["name"]: item["current"] for item in listing["items"]}
    assert by_name["Workspace"]["spend"] == "0.012"
    assert by_name["Workspace"]["utilization_percent"] == "120"
    assert by_name["Workspace"]["remaining"] == "0"
    assert [w["threshold"] for w in by_name["Workspace"]["warnings"]] == [50, 80, 100]
    assert [w["spend"] for w in by_name["Workspace"]["warnings"]] == ["0.008", "0.008", "0.012"]
    assert (by_name["Platform"]["spend"], by_name["Platform"]["warnings"]) == ("0.004", [])

    duplicate = await api.post(
        "/api/v1/finops/budgets",
        headers=headers(),
        json={"name": "Workspace", "monthly_limit": "2"},
    )
    assert duplicate.status_code == 409
    invalid = await api.post(
        "/api/v1/finops/budgets",
        headers=headers(),
        json={"name": "Agent", "scope": "agent", "scope_value": "not-a-uuid", "monthly_limit": "2"},
    )
    assert (invalid.status_code, invalid.json()["error"]["details"]) == (
        422,
        [{"field": "scope_value", "issue": "an agent budget needs an agent id"}],
    )
    viewer = await api.post(
        "/api/v1/finops/budgets",
        headers=headers(user=VIEWER_A, role="viewer"),
        json={"name": "Viewer", "monthly_limit": "2"},
    )
    assert viewer.status_code == 403
    archived = await api.patch(
        f"/api/v1/finops/budgets/{budget['id']}", headers=headers(), json={"status": "archived"}
    )
    assert archived.json()["status"] == "archived"
    assert [i["name"] for i in (await get_json(api, "/budgets", headers()))["items"]] == [
        "Platform"
    ]


async def test_breakdowns_drill_down_and_tenant_isolation(
    api: httpx.AsyncClient,
    consumer: UsageConsumer,
    headers: Callable[..., dict[str, str]],
) -> None:
    await create_price(api, headers())
    await api.put(
        f"/api/v1/finops/allocations/{AGENT_1}", headers=headers(), json={"team": "platform"}
    )
    await consumer.handle(usage_event(usage_id="u-1"))
    await consumer.handle(
        usage_event(
            usage_id="u-2",
            agent_id=AGENT_2,
            kind="claude_code",
            producer="ingestion",
            occurred_at="2026-12-11T08:00:00Z",
        )
    )
    await consumer.handle(
        usage_event(
            usage_id="u-3", provider="openai", model="gpt-5", occurred_at="2026-12-11T09:00:00Z"
        )
    )
    await consumer.handle(usage_event(TENANT_B, usage_id="u-b"))

    async def breakdown(dimension: str) -> list[tuple[str, int, list[str]]]:
        body = await get_json(api, "/breakdown", headers(), dimension=dimension, **DECEMBER)
        return [
            (item["key"], item["records"], [cost["total"] for cost in item["costs"]])
            for item in body["items"]
        ]

    assert await breakdown("team") == [("platform", 2, ["0.004"]), ("unassigned", 1, ["0.004"])]
    assert await breakdown("agent") == [(str(AGENT_1), 2, ["0.004"]), (str(AGENT_2), 1, ["0.004"])]
    assert await breakdown("model") == [
        ("anthropic/claude-sonnet-4", 2, ["0.008"]),
        ("openai/gpt-5", 1, []),
    ]
    assert await breakdown("source") == [("claude_code", 1, ["0.004"]), ("native", 2, ["0.004"])]
    assert await breakdown("date") == [("2026-12-10", 1, ["0.004"]), ("2026-12-11", 2, ["0.004"])]

    page = await get_json(api, "/cost-lines", headers(), team="platform", limit=1, **DECEMBER)
    assert [i["usage_id"] for i in page["items"]] == ["u-3"]
    cursor = page["next_cursor"]
    page = await get_json(
        api, "/cost-lines", headers(), team="platform", limit=1, cursor=cursor, **DECEMBER
    )
    assert ([i["usage_id"] for i in page["items"]], page["next_cursor"]) == (["u-1"], None)
    other_query = await api.get(
        "/api/v1/finops/cost-lines",
        headers=headers(),
        params={"team": "unassigned", "limit": 1, "cursor": cursor, **DECEMBER},
    )
    assert other_query.status_code == 400
    b_headers = headers(user=ADMIN_B, tenant=TENANT_B)
    other_tenant = await api.get(
        "/api/v1/finops/cost-lines",
        headers=b_headers,
        params={"team": "platform", "limit": 1, "cursor": cursor, **DECEMBER},
    )
    assert other_tenant.status_code == 400

    budget = await api.post(
        "/api/v1/finops/budgets", headers=headers(), json={"name": "A only", "monthly_limit": "5"}
    )
    repricing = await api.post(
        "/api/v1/finops/repricings", headers=headers(), json={**DECEMBER, "reason": "Tenant A"}
    )
    for path in (
        "/cost-lines/u-1",
        f"/budgets/{budget.json()['id']}",
        f"/repricings/{repricing.json()['id']}",
        f"/repricings/{repricing.json()['id']}/changes",
    ):
        response = await api.get(f"/api/v1/finops{path}", headers=b_headers)
        assert (response.status_code, response.json()["error"]["code"]) == (404, "not_found")
    b_summary = await december_summary(api, b_headers)
    assert (b_summary["totals"]["records"], b_summary["totals"]["missing_rate_records"]) == (1, 1)
    window = await api.get(
        "/api/v1/finops/summary",
        headers=headers(),
        params={"from": "2026-02-01T00:00:00Z", "until": "2027-03-01T00:00:00Z"},
    )
    assert window.status_code == 200
    too_wide = await api.get(
        "/api/v1/finops/summary",
        headers=headers(),
        params={"from": "2025-01-01T00:00:00Z", "until": "2027-03-01T00:00:00Z"},
    )
    assert (too_wide.status_code, too_wide.json()["error"]["code"]) == (422, "validation_failed")
