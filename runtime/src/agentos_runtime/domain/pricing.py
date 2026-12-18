"""Estimated cost from a versioned rate card. Decimal only; never floats.

Rounding rule: cost = sum(tokens x rate per million) / 1,000,000, kept exactly and stored with
12 decimal places (ROUND_HALF_EVEN). Display rounding is the consumer's choice.
"""

import json
from dataclasses import dataclass
from decimal import ROUND_HALF_EVEN, Decimal
from pathlib import Path
from typing import Any, Literal

MILLION = Decimal(1_000_000)
STORAGE_QUANTUM = Decimal("1e-12")
CATEGORIES = ("input_uncached", "cache_read", "cache_write", "output")
PricingStatus = Literal["priced", "missing_rate", "unpriced"]


@dataclass(frozen=True, slots=True)
class Tokens:
    """Non-overlapping categories; None means the provider did not report it (never zero)."""

    input_uncached: int | None
    cache_read: int | None = 0
    cache_write: int | None = 0
    output: int | None = 0
    reasoning: int | None = None

    @property
    def missing(self) -> list[str]:
        return [name for name in CATEGORIES if getattr(self, name) is None]


UNREPORTED = Tokens(None, None, None, None)


@dataclass(frozen=True, slots=True)
class Pricing:
    status: PricingStatus
    rate_version: str | None
    estimated_cost: Decimal | None
    currency: str = "USD"


@dataclass(frozen=True, slots=True)
class RateCard:
    version: str
    rates: dict[tuple[str, str], dict[str, Decimal]]

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> "RateCard":
        if data.get("currency") != "USD":
            raise ValueError("rate card currency must be USD")
        rates: dict[tuple[str, str], dict[str, Decimal]] = {}
        for key, values in data["models"].items():
            provider, _, model = key.partition("/")
            rates[(provider, model)] = {name: Decimal(str(values[name])) for name in CATEGORIES}
        return cls(version=str(data["version"]), rates=rates)

    @classmethod
    def load(cls, path: Path) -> "RateCard":
        return cls.from_json(json.loads(path.read_text()))

    def has_rate(self, provider: str, model: str) -> bool:
        return (provider, model) in self.rates

    def price(self, provider: str, model: str, tokens: Tokens | None) -> Pricing:
        if tokens is None or tokens.missing:
            return Pricing("unpriced", None, None)
        rate = self.rates.get((provider, model))
        if rate is None:
            return Pricing("missing_rate", self.version, None)
        total = sum(
            (Decimal(getattr(tokens, name)) * rate[name] for name in CATEGORIES), Decimal(0)
        )
        cost = (total / MILLION).quantize(STORAGE_QUANTUM, rounding=ROUND_HALF_EVEN)
        return Pricing("priced", self.version, cost)


def money(value: Decimal) -> str:
    """Decimal string with 6 to 12 decimal places, e.g. Decimal('0.004') -> '0.004000'."""
    text = f"{value.quantize(STORAGE_QUANTUM, rounding=ROUND_HALF_EVEN):f}"
    whole, _, fraction = text.partition(".")
    fraction = fraction.rstrip("0").ljust(6, "0")
    return f"{whole}.{fraction}"
