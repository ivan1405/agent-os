"""Bundled list prices for models a tenant has not priced, applied with audited repricing."""

from collections.abc import Callable
from datetime import datetime

import httpx
import pytest
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_finops.adapters.licensing import EntitlementGate
from agentos_finops.adapters.list_prices import bundled_list_prices
from agentos_finops.application.ingest import UsageConsumer
from agentos_finops.application.list_prices import ListPricer
from tests.conftest import ADMIN_B, TENANT_A, TENANT_B, FakeLicensing, usage_event
from tests.integration.helpers import SONNET_V1, create_price, get_json

pytestmark = pytest.mark.integration


@pytest.fixture
def consumer(engine: AsyncEngine, gate: EntitlementGate, clock: list[datetime]) -> UsageConsumer:
    return UsageConsumer(engine, gate, lambda: clock[0])


@pytest.fixture
def pricer(engine: AsyncEngine, gate: EntitlementGate, clock: list[datetime]) -> ListPricer:
    return ListPricer(engine, gate, bundled_list_prices(), lambda: clock[0])


async def test_models_without_a_price_get_the_list_price_through_an_audited_repricing(
    api: httpx.AsyncClient,
    consumer: UsageConsumer,
    pricer: ListPricer,
    licensing: FakeLicensing,
    headers: Callable[..., dict[str, str]],
) -> None:
    licensing.statuses[TENANT_A] = licensing.statuses[TENANT_B] = "active"
    await create_price(api, headers())
    opus = "claude-opus-4-5-20251101"
    await consumer.handle(
        usage_event(usage_id="u-opus", model=opus, cache_read=4000, cache_write=2000)
    )
    await consumer.handle(
        usage_event(usage_id="u-copilot", provider="github-copilot", model="gpt-5-mini")
    )
    await consumer.handle(usage_event(usage_id="u-own-price"))
    await consumer.handle(usage_event(usage_id="u-unknown", model="claude-next"))
    await consumer.handle(usage_event(TENANT_B, usage_id="u-unlicensed", model=opus))
    licensing.statuses[TENANT_B] = "suspended"

    assert await pricer.run_once() == 2

    lines = {
        usage_id: await get_json(api, f"/cost-lines/{usage_id}", headers())
        for usage_id in ("u-opus", "u-copilot", "u-own-price", "u-unknown")
    }
    assert {k: (v["basis"], v["amount"], v["rate_version"]) for k, v in lines.items()} == {
        "u-opus": ("estimated", "0.02575", f"anthropic/{opus}@2020-01-01#r1"),
        "u-copilot": ("estimated", "0.00075", "github-copilot/gpt-5-mini@2020-01-01#r1"),
        "u-own-price": ("estimated", "0.004", SONNET_V1),
        "u-unknown": ("unpriced", None, None),
    }
    assert lines["u-opus"]["components"] == {
        "input_uncached": "0.005",
        "cache_read": "0.002",
        "cache_write": "0.0125",
        "output": "0.00625",
    }
    versions = await get_json(api, "/price-versions", headers())
    assert sorted((v["provider"], v["model"], v["note"]) for v in versions["items"]) == [
        ("anthropic", opus, "List price of anthropic/claude-opus-4-5 (genai-prices-5d47d859db80)"),
        ("anthropic", "claude-sonnet-4", None),
        (
            "github-copilot",
            "gpt-5-mini",
            "List price of openai/gpt-5-mini (genai-prices-5d47d859db80)",
        ),
    ]
    repricings = await get_json(api, "/repricings", headers())
    assert sorted((r["reason"], r["changed"]) for r in repricings["items"]) == [
        (f"List price for anthropic/{opus}", 1),
        ("List price for github-copilot/gpt-5-mini", 1),
    ]
    assert await pricer.run_once() == 0

    licensing.statuses[TENANT_B] = "active"
    other = await get_json(api, "/cost-lines/u-unlicensed", headers(ADMIN_B, TENANT_B))
    assert (other["basis"], other["unpriced_reason"]) == ("unpriced", "no_price_version")
    assert await pricer.run_once() == 1
    other = await get_json(api, "/cost-lines/u-unlicensed", headers(ADMIN_B, TENANT_B))
    assert (other["basis"], other["amount"]) == ("estimated", "0.01125")
