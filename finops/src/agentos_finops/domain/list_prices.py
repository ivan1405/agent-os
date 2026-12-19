"""Public API list prices bundled with FinOps, used to estimate cost for models a tenant has not
priced itself. The list is a subset of pydantic/genai-prices (MIT), as AgentsView uses."""

import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any

from agentos_finops.domain.pricing import TOKEN_CATEGORIES

# Applies to usage recorded before the first dated price change of a model.
LIST_PRICES_FROM = datetime(2020, 1, 1, tzinfo=UTC)
# Usage these providers report runs on the API vendors' models under a subscription: it is
# priced at the vendor's API list price, an API-equivalent estimate rather than the invoice.
RESELLERS = frozenset({"github-copilot"})


@dataclass(frozen=True, slots=True)
class ListPrice:
    effective_from: datetime
    rates: Mapping[str, Decimal | None]


@dataclass(frozen=True, slots=True)
class ListedModel:
    provider: str
    id: str
    match: Mapping[str, Any]
    prices: tuple[ListPrice, ...]


def _matches(rule: Mapping[str, Any], name: str) -> bool:
    (operator, value), *_ = rule.items()
    if operator == "or":
        return any(_matches(item, name) for item in value)
    if operator == "and":
        return all(_matches(item, name) for item in value)
    if operator == "equals":
        return name == str(value)
    if operator == "starts_with":
        return name.startswith(str(value))
    if operator == "ends_with":
        return name.endswith(str(value))
    if operator == "contains":
        return str(value) in name
    if operator == "regex":
        return re.search(str(value), name) is not None
    raise ValueError(f"unknown list price match operator {operator!r}")


@dataclass(frozen=True, slots=True)
class ListPrices:
    version: str
    models: tuple[ListedModel, ...]

    @classmethod
    def from_document(cls, document: Mapping[str, Any]) -> "ListPrices":
        models = []
        for model in document["models"]:
            prices = []
            for era in model["prices"]:
                start = era["from"]
                prices.append(
                    ListPrice(
                        effective_from=(
                            datetime.combine(date.fromisoformat(start), datetime.min.time(), UTC)
                            if start
                            else LIST_PRICES_FROM
                        ),
                        rates={
                            category: Decimal(era[category])
                            if era.get(category) is not None
                            else None
                            for category in TOKEN_CATEGORIES
                        },
                    )
                )
            models.append(
                ListedModel(model["provider"], model["id"], model["match"], tuple(prices))
            )
        return cls(document["version"], tuple(models))

    @property
    def providers(self) -> frozenset[str]:
        return frozenset(model.provider for model in self.models)

    def lookup(self, provider: str, model: str) -> ListedModel | None:
        """The first listed model matching `model`, searched in the provider's own list, or in
        every vendor's list for a reseller. None for other providers and unknown models."""
        if provider not in self.providers | RESELLERS:
            return None
        name = model.strip().lower()
        candidates: Sequence[ListedModel] = [
            listed for listed in self.models if provider in RESELLERS or listed.provider == provider
        ]
        return next((listed for listed in candidates if _matches(listed.match, name)), None)
