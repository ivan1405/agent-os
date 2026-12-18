"""Audited repricing of existing cost lines against the current price tables."""

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import Row, select, tuple_, update
from sqlalchemy.ext.asyncio import AsyncConnection

from agentos_finops.adapters.tables import cost_lines, repricing_changes, repricings
from agentos_finops.application.budgets import evaluate_budgets
from agentos_finops.application.costlines import cost_columns, fact_from_row
from agentos_finops.application.prices import load_versions
from agentos_finops.domain.budgets import month_of
from agentos_finops.domain.money import format_decimal
from agentos_finops.domain.pricing import MISSING_TOKENS, applicable_version, price_usage


@dataclass(frozen=True, slots=True)
class RepricingScope:
    from_at: datetime
    until_at: datetime
    provider: str | None = None
    model: str | None = None


async def reprice(
    conn: AsyncConnection,
    *,
    tenant_id: UUID,
    actor: UUID,
    scope: RepricingScope,
    reason: str,
    now: datetime,
) -> Row[Any]:
    """Recompute estimated and unpriced lines in scope. Provider-reported lines are facts and
    are never repriced. Every changed line is recorded with its old and new values."""
    repricing_id = uuid4()
    conditions = [
        cost_lines.c.tenant_id == tenant_id,
        cost_lines.c.occurred_at >= scope.from_at,
        cost_lines.c.occurred_at < scope.until_at,
        cost_lines.c.basis != "provider_reported",
    ]
    if scope.provider is not None:
        conditions.append(cost_lines.c.provider == scope.provider)
    if scope.model is not None:
        conditions.append(cost_lines.c.model == scope.model)
    rows = (
        await conn.execute(
            select(cost_lines)
            .where(*conditions)
            .order_by(cost_lines.c.occurred_at, cost_lines.c.usage_id)
            .with_for_update()
        )
    ).all()
    versions = await load_versions(conn, tenant_id, scope.provider, scope.model)
    before: dict[str, Decimal] = defaultdict(Decimal)
    after: dict[str, Decimal] = defaultdict(Decimal)
    unpriced_before = unpriced_after = missing_tokens_before = missing_tokens_after = 0
    changes: list[dict[str, Any]] = []
    months: set[str] = set()
    for row in rows:
        fact = fact_from_row(row)
        new = price_usage(
            fact, applicable_version(versions, fact.provider, fact.model, fact.occurred_at)
        )
        if row.amount is None:
            if (row.unpriced_reason or "").startswith(MISSING_TOKENS):
                missing_tokens_before += 1
            else:
                unpriced_before += 1
        else:
            before[row.currency] += row.amount
        if new.amount is None or new.currency is None:
            if (new.unpriced_reason or "").startswith(MISSING_TOKENS):
                missing_tokens_after += 1
            else:
                unpriced_after += 1
        else:
            after[new.currency] += new.amount
        old_key = (row.basis, row.amount, row.currency, row.price_version_id, row.rate_version)
        new_key = (new.basis, new.amount, new.currency, new.price_version_id, new.rate_version)
        if old_key == new_key:
            continue
        await conn.execute(
            update(cost_lines)
            .where(cost_lines.c.tenant_id == tenant_id, cost_lines.c.usage_id == row.usage_id)
            .values(**cost_columns(new), priced_at=now, repricing_id=repricing_id)
        )
        changes.append(
            {
                "repricing_id": repricing_id,
                "usage_id": row.usage_id,
                "tenant_id": tenant_id,
                "old_basis": row.basis,
                "old_amount": row.amount,
                "old_currency": row.currency,
                "old_rate_version": row.rate_version,
                "new_basis": new.basis,
                "new_amount": new.amount,
                "new_currency": new.currency,
                "new_rate_version": new.rate_version,
            }
        )
        months.add(month_of(fact.occurred_at))
    currencies = sorted(set(before) | set(after))
    totals = {
        "currencies": {
            currency: {
                "before": format_decimal(before[currency]),
                "after": format_decimal(after[currency]),
            }
            for currency in currencies
        },
        "missing_rate_records": {"before": unpriced_before, "after": unpriced_after},
        "missing_token_records": {"before": missing_tokens_before, "after": missing_tokens_after},
    }
    record = (
        await conn.execute(
            repricings.insert()
            .values(
                id=repricing_id,
                tenant_id=tenant_id,
                requested_by=actor,
                reason=reason,
                from_at=scope.from_at,
                until_at=scope.until_at,
                provider=scope.provider,
                model=scope.model,
                examined=len(rows),
                changed=len(changes),
                totals=totals,
                created_at=now,
            )
            .returning(*repricings.c)
        )
    ).one()
    if changes:
        await conn.execute(repricing_changes.insert(), changes)
    for month in sorted(months):
        await evaluate_budgets(conn, tenant_id, month, now)
    return record


async def get_repricing(
    conn: AsyncConnection, tenant_id: UUID, repricing_id: UUID
) -> Row[Any] | None:
    return (
        await conn.execute(
            select(repricings).where(
                repricings.c.tenant_id == tenant_id, repricings.c.id == repricing_id
            )
        )
    ).first()


async def list_repricings(conn: AsyncConnection, tenant_id: UUID, limit: int) -> Sequence[Row[Any]]:
    return (
        await conn.execute(
            select(repricings)
            .where(repricings.c.tenant_id == tenant_id)
            .order_by(repricings.c.created_at.desc())
            .limit(limit)
        )
    ).all()


async def list_changes(
    conn: AsyncConnection, tenant_id: UUID, repricing_id: UUID, after: str | None, limit: int
) -> Sequence[Row[Any]]:
    query = select(repricing_changes).where(
        repricing_changes.c.tenant_id == tenant_id,
        repricing_changes.c.repricing_id == repricing_id,
    )
    if after is not None:
        query = query.where(tuple_(repricing_changes.c.usage_id) > tuple_(after))
    return (await conn.execute(query.order_by(repricing_changes.c.usage_id).limit(limit))).all()
