"""Monthly advisory budgets. Budgets never block execution."""

from collections.abc import Iterable
from datetime import UTC, datetime
from decimal import Decimal, localcontext
from typing import Literal

from agentos_finops.domain.money import money_context

BudgetScope = Literal["tenant", "team", "agent", "model", "source"]
DEFAULT_THRESHOLDS: tuple[int, ...] = (50, 80, 100)


def month_bounds(month: str) -> tuple[datetime, datetime]:
    """'2026-12' -> [2026-12-01T00:00Z, 2027-01-01T00:00Z). Months are UTC calendar months."""
    start = datetime.strptime(month, "%Y-%m").replace(tzinfo=UTC)
    end = (
        start.replace(year=start.year + 1, month=1)
        if start.month == 12
        else start.replace(month=start.month + 1)
    )
    return start, end


def month_of(moment: datetime) -> str:
    return moment.astimezone(UTC).strftime("%Y-%m")


def crossed_thresholds(limit: Decimal, spend: Decimal, thresholds: Iterable[int]) -> list[int]:
    """Thresholds (percent of the monthly limit) that `spend` has reached, ascending."""
    with localcontext(money_context()):
        return sorted(
            threshold for threshold in set(thresholds) if spend * 100 >= limit * threshold
        )


def utilization_percent(limit: Decimal, spend: Decimal) -> Decimal:
    """Spend as a percentage of the limit, rounded half-even to two decimals for display."""
    with localcontext(money_context()):
        return (spend * 100 / limit).quantize(Decimal("0.01"))
