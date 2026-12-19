"""Bundled list prices for models a tenant has not priced itself, applied with an audited
repricing so their recorded usage gets an estimated cost, as AgentsView shows."""

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import exists, func, select
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from agentos_finops.adapters.licensing import EntitlementGate, LicensingUnavailableError
from agentos_finops.adapters.tables import cost_lines, price_versions
from agentos_finops.application.prices import create_price_version
from agentos_finops.application.repricing import RepricingScope, reprice
from agentos_finops.domain.list_prices import ListPrices

# created_by of list price versions and requested_by of their repricings.
LIST_PRICES_ACTOR = UUID("00000000-0000-4000-8000-00000000f1a5")
NO_PRICE_VERSION = "no_price_version"


async def apply_list_prices(
    conn: AsyncConnection, tenant_id: UUID, list_prices: ListPrices, now: datetime
) -> int:
    """For each listed model with usage but no price version of the tenant's own, create its
    list price versions and reprice its lines. Returns the number of lines changed. A model the
    tenant has any price version for keeps the tenant's prices."""
    unpriced = (
        await conn.execute(
            select(
                cost_lines.c.provider,
                cost_lines.c.model,
                func.min(cost_lines.c.occurred_at),
                func.max(cost_lines.c.occurred_at),
            )
            .where(
                cost_lines.c.tenant_id == tenant_id,
                cost_lines.c.unpriced_reason == NO_PRICE_VERSION,
            )
            .group_by(cost_lines.c.provider, cost_lines.c.model)
            .order_by(cost_lines.c.provider, cost_lines.c.model)
        )
    ).all()
    changed = 0
    for provider, model, first, last in unpriced:
        listed = list_prices.lookup(provider, model)
        if listed is None or await conn.scalar(
            select(
                exists().where(
                    price_versions.c.tenant_id == tenant_id,
                    price_versions.c.provider == provider,
                    price_versions.c.model == model,
                )
            )
        ):
            continue
        for price in listed.prices:
            await create_price_version(
                conn,
                tenant_id=tenant_id,
                actor=LIST_PRICES_ACTOR,
                provider=provider,
                model=model,
                currency="USD",
                effective_from=price.effective_from,
                rates=price.rates,
                note=f"List price of {listed.provider}/{listed.id} ({list_prices.version})",
                now=now,
            )
        record = await reprice(
            conn,
            tenant_id=tenant_id,
            actor=LIST_PRICES_ACTOR,
            scope=RepricingScope(first, last + timedelta(microseconds=1), provider, model),
            reason=f"List price for {provider}/{model}",
            now=now,
        )
        changed += record.changed
    return changed


class ListPricer:
    """Applies list prices for every licensed tenant with usage of a listed, unpriced model."""

    def __init__(
        self,
        engine: AsyncEngine,
        gate: EntitlementGate,
        list_prices: ListPrices,
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._engine = engine
        self._gate = gate
        self._list_prices = list_prices
        self._clock = clock

    async def run_once(self) -> int:
        async with self._engine.connect() as conn:
            pending = (
                await conn.execute(
                    select(cost_lines.c.tenant_id, cost_lines.c.provider, cost_lines.c.model)
                    .where(cost_lines.c.unpriced_reason == NO_PRICE_VERSION)
                    .distinct()
                )
            ).all()
        tenants = sorted(
            {
                row.tenant_id
                for row in pending
                if self._list_prices.lookup(row.provider, row.model) is not None
            },
            key=str,
        )
        changed = 0
        for tenant_id in tenants:
            try:
                if await self._gate.status(tenant_id) != "active":
                    continue
            except LicensingUnavailableError:
                continue
            async with self._engine.begin() as conn:
                changed += await apply_list_prices(
                    conn, tenant_id, self._list_prices, self._clock()
                )
        return changed
