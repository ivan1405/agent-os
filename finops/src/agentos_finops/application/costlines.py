"""Writing usage facts as cost lines. The (tenant_id, usage_id) key makes every path converge."""

from collections.abc import Sequence
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Row, and_, func, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from agentos_finops.adapters.tables import cost_lines, skipped_periods
from agentos_finops.application.prices import applicable_price
from agentos_finops.domain.budgets import month_of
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
        "imported_by": fact.imported_by,
        "initiated_by": fact.initiated_by,
        "input_uncached": fact.input_uncached,
        "cache_read": fact.cache_read,
        "cache_write": fact.cache_write,
        "output": fact.output,
        "reasoning": fact.reasoning,
        "missing_categories": list(fact.missing_categories),
        "provider_reported_cost": fact.provider_reported_cost,
        "provider_reported_currency": fact.provider_reported_currency,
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
        imported_by=data["imported_by"],
        input_uncached=data["input_uncached"],
        cache_read=data["cache_read"],
        cache_write=data["cache_write"],
        output=data["output"],
        reasoning=data["reasoning"],
        missing_categories=tuple(data["missing_categories"]),
        provider_reported_cost=Decimal(reported) if reported is not None else None,
        provider_reported_currency=data["provider_reported_currency"],
        producer_rate_version=data["producer_rate_version"],
        producer_estimated_cost=Decimal(estimated) if estimated is not None else None,
        initiated_by=data["initiated_by"],
    )


# A later delivery of the same usage key replaces the stored line only when it reports a
# strict subset of the missing token categories (a more complete record of the same call).
UPGRADE_COLUMNS = (
    "input_uncached",
    "cache_read",
    "cache_write",
    "output",
    "reasoning",
    "missing_categories",
    "provider_reported_cost",
    "provider_reported_currency",
    "producer_rate_version",
    "producer_estimated_cost",
    "basis",
    "amount",
    "currency",
    "price_version_id",
    "rate_version",
    "components",
    "unpriced_reason",
    "priced_at",
)


async def store_usage(conn: AsyncConnection, fact: UsageFact, via: str, now: datetime) -> bool:
    """Insert one priced cost line. False when the usage key already exists with the same or
    more complete token counts (replay, reimport, overlapping backfill): the stored line wins
    and totals never double count. True for a new line or a completeness upgrade."""
    version = await applicable_price(
        conn, fact.tenant_id, fact.provider, fact.model, fact.occurred_at
    )
    cost = price_usage(fact, version)
    statement = pg_insert(cost_lines).values(
        **fact_columns(fact),
        **cost_columns(cost),
        ingested_via=via,
        received_at=now,
        priced_at=now,
    )
    excluded = statement.excluded
    statement = statement.on_conflict_do_update(
        index_elements=["tenant_id", "usage_id"],
        set_={**{name: excluded[name] for name in UPGRADE_COLUMNS}, "repricing_id": None},
        where=and_(
            cost_lines.c.missing_categories.contains(excluded.missing_categories),
            func.cardinality(cost_lines.c.missing_categories)
            > func.cardinality(excluded.missing_categories),
        ),
    )
    stored = (await conn.execute(statement.returning(cost_lines.c.usage_id))).first() is not None
    for column, person in (("imported_by", fact.imported_by), ("initiated_by", fact.initiated_by)):
        if stored or person is None:
            continue
        # A redelivery (or backfill) can name the person behind the usage after the line was
        # first stored without it; record that without touching the priced line.
        await conn.execute(
            update(cost_lines)
            .where(
                cost_lines.c.tenant_id == fact.tenant_id,
                cost_lines.c.usage_id == fact.usage_id,
                cost_lines.c[column].is_(None),
            )
            .values({column: person})
        )
    return stored


async def reattribute_usage(
    conn: AsyncConnection,
    tenant_id: UUID,
    source: str,
    session_ids: Sequence[str],
    agent_id: UUID | None,
) -> set[str]:
    """Move stored imported usage of these sessions to their agent. Returns the months it moved
    in, so their budgets can be re-evaluated."""
    rows = await conn.execute(
        update(cost_lines)
        .where(
            cost_lines.c.tenant_id == tenant_id,
            cost_lines.c.producer == "ingestion",
            cost_lines.c.source_kind == source,
            cost_lines.c.session_id.in_(session_ids),
            cost_lines.c.agent_id.is_distinct_from(agent_id),
        )
        .values(agent_id=agent_id, agent_version=None)
        .returning(cost_lines.c.occurred_at)
    )
    return {month_of(row.occurred_at) for row in rows}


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
