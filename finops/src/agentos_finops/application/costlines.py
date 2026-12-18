"""Writing usage facts as cost lines. The (tenant_id, usage_id) key makes every path converge."""

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Row, func
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from agentos_finops.adapters.tables import cost_lines, skipped_periods
from agentos_finops.application.prices import applicable_price
from agentos_finops.domain.money import format_decimal
from agentos_finops.domain.pricing import CostResult, price_usage
from agentos_finops.domain.usage import UsageFact


def cost_columns(cost: CostResult) -> dict[str, Any]:
    return {
        "basis": cost.basis,
        "amount": cost.amount,
        "currency": cost.currency,
        "price_version_id": cost.price_version_id,
        "rate_version": cost.rate_version,
        "components": {key: format_decimal(value) for key, value in cost.components.items()},
        "unpriced_reason": cost.unpriced_reason,
    }


def fact_columns(fact: UsageFact) -> dict[str, Any]:
    return {
        "tenant_id": fact.tenant_id,
        "usage_id": fact.usage_id,
        "occurred_at": fact.occurred_at,
        "source_kind": fact.source_kind,
        "producer": fact.producer,
        "provider": fact.provider,
        "model": fact.model,
        "agent_id": fact.agent_id,
        "agent_version": fact.agent_version,
        "run_id": fact.run_id,
        "session_id": fact.session_id,
        "simulated": fact.simulated,
        "input_uncached": fact.input_uncached,
        "cache_read": fact.cache_read,
        "cache_write": fact.cache_write,
        "output": fact.output,
        "reasoning": fact.reasoning,
        "provider_reported_cost": fact.provider_reported_cost,
        "producer_rate_version": fact.producer_rate_version,
        "producer_estimated_cost": fact.producer_estimated_cost,
    }


def fact_from_row(row: Row[Any]) -> UsageFact:
    data = row._mapping
    reported = data["provider_reported_cost"]
    estimated = data["producer_estimated_cost"]
    return UsageFact(
        tenant_id=data["tenant_id"],
        usage_id=data["usage_id"],
        occurred_at=data["occurred_at"],
        source_kind=data["source_kind"],
        producer=data["producer"],
        provider=data["provider"],
        model=data["model"],
        agent_id=data["agent_id"],
        agent_version=data["agent_version"],
        run_id=data["run_id"],
        session_id=data["session_id"],
        simulated=data["simulated"],
        input_uncached=data["input_uncached"],
        cache_read=data["cache_read"],
        cache_write=data["cache_write"],
        output=data["output"],
        reasoning=data["reasoning"],
        provider_reported_cost=Decimal(reported) if reported is not None else None,
        producer_rate_version=data["producer_rate_version"],
        producer_estimated_cost=Decimal(estimated) if estimated is not None else None,
    )


async def store_usage(conn: AsyncConnection, fact: UsageFact, via: str, now: datetime) -> bool:
    """Insert one priced cost line. False when the usage key already exists (replay, reimport,
    overlapping backfill): the first stored line wins and totals never double count."""
    version = await applicable_price(
        conn, fact.tenant_id, fact.provider, fact.model, fact.occurred_at
    )
    cost = price_usage(fact, version)
    statement = (
        pg_insert(cost_lines)
        .values(
            **fact_columns(fact),
            **cost_columns(cost),
            ingested_via=via,
            received_at=now,
            priced_at=now,
        )
        .on_conflict_do_nothing(index_elements=["tenant_id", "usage_id"])
        .returning(cost_lines.c.usage_id)
    )
    return (await conn.execute(statement)).first() is not None


async def record_skip(
    conn: AsyncConnection, tenant_id: UUID, occurred_at: datetime, reason: str, now: datetime
) -> None:
    """Count one skipped usage event against its UTC day. New skips reopen a recovered day."""
    statement = pg_insert(skipped_periods).values(
        tenant_id=tenant_id,
        day=occurred_at.astimezone(UTC).date(),
        reason=reason,
        events=1,
        first_occurred_at=occurred_at,
        last_occurred_at=occurred_at,
        first_skipped_at=now,
        last_skipped_at=now,
    )
    statement = statement.on_conflict_do_update(
        index_elements=["tenant_id", "day", "reason"],
        set_={
            "events": skipped_periods.c.events + 1,
            "first_occurred_at": func.least(
                skipped_periods.c.first_occurred_at, statement.excluded.first_occurred_at
            ),
            "last_occurred_at": func.greatest(
                skipped_periods.c.last_occurred_at, statement.excluded.last_occurred_at
            ),
            "last_skipped_at": statement.excluded.last_skipped_at,
            "recovered_by": None,
            "recovered_at": None,
        },
    )
    await conn.execute(statement)
