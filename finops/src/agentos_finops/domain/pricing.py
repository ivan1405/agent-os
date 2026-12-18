"""Effective-dated price tables and the cost of one usage fact."""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, localcontext
from typing import Literal
from uuid import UUID

from agentos_finops.domain.money import money_context, round_amount, token_cost
from agentos_finops.domain.usage import UsageFact

TOKEN_CATEGORIES: tuple[str, ...] = ("input_uncached", "cache_read", "cache_write", "output")
CostBasis = Literal["provider_reported", "estimated", "unpriced"]


@dataclass(frozen=True, slots=True)
class PriceVersion:
    """One immutable price table version for a provider model.

    A rate of None means the category has no price: usage with tokens in it stays unpriced.
    The version that applies at time t is the one with the latest `effective_from <= t`;
    among equal dates the highest `revision` (the most recent correction) wins.
    """

    id: UUID
    revision: int
    provider: str
    model: str
    currency: str
    effective_from: datetime
    rates: Mapping[str, Decimal | None]

    @property
    def label(self) -> str:
        return f"{self.provider}/{self.model}@{self.effective_from:%Y-%m-%d}#r{self.revision}"


@dataclass(frozen=True, slots=True)
class CostResult:
    basis: CostBasis
    amount: Decimal | None
    currency: str | None
    price_version_id: UUID | None
    rate_version: str | None
    components: dict[str, Decimal] = field(default_factory=dict)
    unpriced_reason: str | None = None


def applicable_version(
    versions: Iterable[PriceVersion], provider: str, model: str, at: datetime
) -> PriceVersion | None:
    candidates = [
        version
        for version in versions
        if version.provider == provider and version.model == model and version.effective_from <= at
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda version: (version.effective_from, version.revision))


MISSING_TOKENS = "missing_tokens:"


def price_usage(fact: UsageFact, version: PriceVersion | None) -> CostResult:
    """Provider-reported cost wins; otherwise estimate from the price table; otherwise unpriced.

    Unpriced reasons, in order of precedence:
    - `missing_tokens:<category>[,<category>...]`: the source did not report these billable
      categories (null in usage.recorded.v1 1.1). A missing count is never priced as zero.
    - `no_price_version`: no price table version applies to the provider model at that time.
    - `no_rate:<category>`: the applicable version has no rate for a category with tokens.
    """
    if fact.provider_reported_cost is not None:
        return CostResult(
            basis="provider_reported",
            amount=round_amount(fact.provider_reported_cost),
            currency=fact.provider_reported_currency or "USD",
            price_version_id=None,
            rate_version=None,
        )
    if missing := fact.missing_billable():
        return CostResult(
            basis="unpriced",
            amount=None,
            currency=None,
            price_version_id=None,
            rate_version=None,
            unpriced_reason=MISSING_TOKENS + ",".join(missing),
        )
    if version is None:
        return CostResult(
            basis="unpriced",
            amount=None,
            currency=None,
            price_version_id=None,
            rate_version=None,
            unpriced_reason="no_price_version",
        )
    components: dict[str, Decimal] = {}
    for category, tokens in fact.billable_tokens().items():
        if not tokens:
            continue
        rate = version.rates.get(category)
        if rate is None:
            return CostResult(
                basis="unpriced",
                amount=None,
                currency=None,
                price_version_id=version.id,
                rate_version=version.label,
                unpriced_reason=f"no_rate:{category}",
            )
        components[category] = token_cost(tokens, rate)
    with localcontext(money_context()):
        exact = sum(components.values(), Decimal(0))
    return CostResult(
        basis="estimated",
        amount=round_amount(exact),
        currency=version.currency,
        price_version_id=version.id,
        rate_version=version.label,
        components={category: round_amount(value) for category, value in components.items()},
    )
