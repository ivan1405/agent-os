"""Imported usage follows its sessions when ingestion maps them to another agent."""

from collections.abc import Callable
from typing import Any
from uuid import UUID

import httpx
import pytest
from agentos_messaging import EventEnvelope
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_finops.adapters.licensing import EntitlementGate
from agentos_finops.adapters.tables import cost_lines
from agentos_finops.application.ingest import AttributionConsumer, UsageConsumer
from tests.conftest import TENANT_A, TENANT_B, FakeLicensing, usage_data
from tests.integration.helpers import DECEMBER, create_price, get_json

pytestmark = pytest.mark.integration
REGISTERED = "7a1b2c3d-0000-4000-8000-00000000000a"


def imported(tenant_id: UUID, session_id: str, usage_id: str, **tokens: Any) -> EventEnvelope:
    data = usage_data(usage_id, kind="claude_code", agent_id=None, **tokens)
    data["source"]["session_id"] = session_id
    return EventEnvelope.new(
        "usage.recorded.v1", producer="ingestion", tenant_id=tenant_id, data=data
    )


def attributed(
    tenant_id: UUID, session_ids: list[str], agent_id: str | None, producer: str = "ingestion"
) -> EventEnvelope:
    return EventEnvelope.new(
        "usage.attributed.v1",
        producer=producer,
        tenant_id=tenant_id,
        data={"source": "claude_code", "session_ids": session_ids, "agent_id": agent_id},
    )


async def breakdown(
    api: httpx.AsyncClient, headers: dict[str, str], dimension: str
) -> dict[str, tuple[int, str | None]]:
    body = await get_json(api, "/breakdown", headers, dimension=dimension, **DECEMBER)
    return {
        group["key"]: (group["records"], group["costs"][0]["total"] if group["costs"] else None)
        for group in body["items"]
    }


async def agents(engine: AsyncEngine, tenant_id: UUID) -> dict[str, UUID | None]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            select(cost_lines.c.usage_id, cost_lines.c.agent_id).where(
                cost_lines.c.tenant_id == tenant_id
            )
        )
        return {row.usage_id: row.agent_id for row in rows}


async def test_attribution_moves_stored_cost_to_the_registered_agent(
    api: httpx.AsyncClient,
    engine: AsyncEngine,
    gate: EntitlementGate,
    headers: Callable[..., dict[str, str]],
    licensing: FakeLicensing,
) -> None:
    licensing.statuses[TENANT_A] = "active"
    licensing.statuses[TENANT_B] = "active"
    await create_price(api, headers())
    usage = UsageConsumer(engine, gate)
    for event in (
        imported(TENANT_A, "session-1", "claude_code:session-1:msg-1"),
        imported(
            TENANT_A, "session-1", "claude_code:session-1:msg-2", input_uncached=2000, output=500
        ),
        imported(TENANT_A, "session-2", "claude_code:session-2:msg-1"),
        imported(TENANT_B, "session-1", "claude_code:session-1:msg-9"),
    ):
        assert await usage.handle(event) == "stored"
    assert await breakdown(api, headers(), "agent") == {"unattributed": (3, "0.016")}
    assert await breakdown(api, headers(), "session") == {
        "session-1": (2, "0.012"),
        "session-2": (1, "0.004"),
    }

    consumer = AttributionConsumer(engine, gate)
    event = attributed(TENANT_A, ["session-1"], REGISTERED)
    assert await consumer.handle(event) == "applied"
    assert await breakdown(api, headers(), "agent") == {
        "unattributed": (1, "0.004"),
        REGISTERED: (2, "0.012"),
    }
    assert await agents(engine, TENANT_B) == {"claude_code:session-1:msg-9": None}

    assert await consumer.handle(event) == "duplicate_event"
    assert await consumer.handle(attributed(TENANT_A, ["session-1"], REGISTERED)) == "ignored"
    forged = attributed(TENANT_A, ["session-2"], REGISTERED, producer="runtime")
    assert await consumer.handle(forged) == "rejected"

    assert await consumer.handle(attributed(TENANT_A, ["session-1"], None)) == "applied"
    assert await breakdown(api, headers(), "agent") == {"unattributed": (3, "0.016")}

    licensing.statuses[TENANT_B] = "revoked"
    assert await consumer.handle(attributed(TENANT_B, ["session-1"], REGISTERED)) == "skipped"
    assert await agents(engine, TENANT_B) == {"claude_code:session-1:msg-9": None}
