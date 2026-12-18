"""Monthly advisory budgets: spend, utilization and threshold warnings. Nothing is blocked."""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, Row, and_, func, select, true, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from agentos_finops.adapters.tables import budget_warnings, budgets, cost_lines, team_allocations
from agentos_finops.domain.budgets import crossed_thresholds, month_bounds, utilization_percent
from agentos_finops.domain.pricing import MISSING_TOKENS


@dataclass(frozen=True, slots=True)
class BudgetWarning:
    threshold: int
    spend: Decimal
    crossed_at: datetime


@dataclass(frozen=True, slots=True)
class BudgetStatus:
    month: str
    spend: Decimal
    remaining: Decimal
    utilization_percent: Decimal
    crossed_thresholds: list[int]
    missing_rate_records: int
    missing_token_records: int
    other_currency_records: int
    warnings: list[BudgetWarning]


def scope_condition(tenant_id: UUID, scope: str, scope_value: str | None) -> ColumnElement[bool]:
    if scope == "tenant":
        return true()
    if scope == "team":
        return cost_lines.c.agent_id.in_(
            select(team_allocations.c.agent_id).where(
                team_allocations.c.tenant_id == tenant_id, team_allocations.c.team == scope_value
            )
        )
    if scope == "agent" and scope_value is not None:
        return cost_lines.c.agent_id == UUID(scope_value)
    if scope == "model":
        return cost_lines.c.model == scope_value
    if scope == "source":
        return cost_lines.c.source_kind == scope_value
    raise ValueError(f"unknown budget scope {scope}")


async def month_spend(
    conn: AsyncConnection, budget: Row[Any], month: str
) -> tuple[Decimal, int, int, int]:
    """(spend in the budget currency, records unpriced for a missing rate, records unpriced for
    missing token categories, records priced in another currency)."""
    start, end = month_bounds(month)
    row = (
        await conn.execute(
            select(
                func.coalesce(
                    func.sum(cost_lines.c.amount).filter(cost_lines.c.currency == budget.currency),
                    0,
                ),
                func.count().filter(
                    cost_lines.c.basis == "unpriced",
                    ~func.coalesce(cost_lines.c.unpriced_reason.startswith(MISSING_TOKENS), False),
                ),
                func.count().filter(cost_lines.c.unpriced_reason.startswith(MISSING_TOKENS)),
                func.count().filter(
                    and_(
                        cost_lines.c.currency.is_not(None),
                        cost_lines.c.currency != budget.currency,
                    )
                ),
            ).where(
                cost_lines.c.tenant_id == budget.tenant_id,
                cost_lines.c.occurred_at >= start,
                cost_lines.c.occurred_at < end,
                scope_condition(budget.tenant_id, budget.scope, budget.scope_value),
            )
        )
    ).one()
    return Decimal(row[0]), int(row[1]), int(row[2]), int(row[3])


async def _record_warnings(
    conn: AsyncConnection, budget: Row[Any], month: str, spend: Decimal, now: datetime
) -> list[int]:
    created: list[int] = []
    for threshold in crossed_thresholds(budget.monthly_limit, spend, budget.thresholds):
        inserted = (
            await conn.execute(
                pg_insert(budget_warnings)
                .values(
                    budget_id=budget.id,
                    month=month,
                    threshold=threshold,
                    tenant_id=budget.tenant_id,
                    spend=spend,
                    monthly_limit=budget.monthly_limit,
                    currency=budget.currency,
                    crossed_at=now,
                )
                .on_conflict_do_nothing()
                .returning(budget_warnings.c.threshold)
            )
        ).first()
        if inserted is not None:
            created.append(threshold)
    return created


async def evaluate_budgets(
    conn: AsyncConnection, tenant_id: UUID, month: str, now: datetime
) -> dict[UUID, list[int]]:
    """Record newly crossed thresholds for every active budget of the tenant."""
    rows = (
        await conn.execute(
            select(budgets).where(budgets.c.tenant_id == tenant_id, budgets.c.status == "active")
        )
    ).all()
    created: dict[UUID, list[int]] = {}
    for budget in rows:
        spend, *_ = await month_spend(conn, budget, month)
        if crossed := await _record_warnings(conn, budget, month, spend, now):
            created[budget.id] = crossed
    return created


async def budget_status(
    conn: AsyncConnection, budget: Row[Any], month: str, now: datetime
) -> BudgetStatus:
    spend, unpriced, missing_tokens, other_currency = await month_spend(conn, budget, month)
    if budget.status == "active":
        await _record_warnings(conn, budget, month, spend, now)
    warnings = [
        BudgetWarning(threshold=row.threshold, spend=row.spend, crossed_at=row.crossed_at)
        for row in await conn.execute(
            select(budget_warnings)
            .where(
                budget_warnings.c.tenant_id == budget.tenant_id,
                budget_warnings.c.budget_id == budget.id,
                budget_warnings.c.month == month,
            )
            .order_by(budget_warnings.c.threshold)
        )
    ]
    limit: Decimal = budget.monthly_limit
    return BudgetStatus(
        month=month,
        spend=spend,
        remaining=max(limit - spend, Decimal(0)),
        utilization_percent=utilization_percent(limit, spend),
        crossed_thresholds=crossed_thresholds(limit, spend, budget.thresholds),
        missing_rate_records=unpriced,
        missing_token_records=missing_tokens,
        other_currency_records=other_currency,
        warnings=warnings,
    )


async def get_budget(conn: AsyncConnection, tenant_id: UUID, budget_id: UUID) -> Row[Any] | None:
    return (
        await conn.execute(
            select(budgets).where(budgets.c.tenant_id == tenant_id, budgets.c.id == budget_id)
        )
    ).first()


async def list_budgets(
    conn: AsyncConnection, tenant_id: UUID, include_archived: bool
) -> Sequence[Row[Any]]:
    query = select(budgets).where(budgets.c.tenant_id == tenant_id)
    if not include_archived:
        query = query.where(budgets.c.status == "active")
    return (await conn.execute(query.order_by(budgets.c.name))).all()


async def create_budget(
    conn: AsyncConnection,
    *,
    tenant_id: UUID,
    actor: UUID,
    name: str,
    scope: str,
    scope_value: str | None,
    currency: str,
    monthly_limit: Decimal,
    thresholds: list[int],
    now: datetime,
) -> Row[Any] | None:
    """None when the tenant already has a budget with this name."""
    return (
        await conn.execute(
            pg_insert(budgets)
            .values(
                id=uuid4(),
                tenant_id=tenant_id,
                name=name,
                scope=scope,
                scope_value=scope_value,
                currency=currency,
                monthly_limit=monthly_limit,
                thresholds=sorted(set(thresholds)),
                status="active",
                created_by=actor,
                created_at=now,
                updated_at=now,
            )
            .on_conflict_do_nothing(constraint="uq_budgets_name")
            .returning(*budgets.c)
        )
    ).first()


async def update_budget(
    conn: AsyncConnection, tenant_id: UUID, budget_id: UUID, changes: dict[str, Any], now: datetime
) -> Row[Any] | None:
    if "thresholds" in changes:
        changes = {**changes, "thresholds": sorted(set(changes["thresholds"]))}
    return (
        await conn.execute(
            update(budgets)
            .where(budgets.c.tenant_id == tenant_id, budgets.c.id == budget_id)
            .values(**changes, updated_at=now)
            .returning(*budgets.c)
        )
    ).first()
