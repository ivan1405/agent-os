from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest

from agentos_finops.domain.money import (
    format_decimal,
    parse_amount,
    parse_rate,
    round_amount,
    token_cost,
)
from agentos_finops.domain.pricing import PriceVersion, applicable_version, price_usage
from agentos_finops.domain.usage import UsageFact, UsageRecordedV1
from tests.conftest import TENANT_A, usage_data

V1 = UUID("00000000-0000-4000-8000-0000000000a1")
V2 = UUID("00000000-0000-4000-8000-0000000000a2")
V3 = UUID("00000000-0000-4000-8000-0000000000a3")


def _fact(**kwargs: object) -> UsageFact:
    payload = UsageRecordedV1.model_validate(usage_data(**kwargs))  # type: ignore[arg-type]
    return UsageFact.from_payload(TENANT_A, "runtime", payload)


def _version(
    rates: dict[str, Decimal | None],
    *,
    version_id: UUID = V1,
    effective: str = "2026-01-01T00:00:00+00:00",
    revision: int = 1,
) -> PriceVersion:
    return PriceVersion(
        id=version_id,
        revision=revision,
        provider="anthropic",
        model="claude-sonnet-4",
        currency="USD",
        effective_from=datetime.fromisoformat(effective),
        rates=rates,
    )


STANDARD = {
    "input_uncached": Decimal("2"),
    "cache_read": None,
    "cache_write": None,
    "output": Decimal("8"),
}


def test_acceptance_arithmetic_is_exactly_four_thousandths() -> None:
    assert token_cost(1000, Decimal("2")) == Decimal("0.002")
    assert token_cost(250, Decimal("8")) == Decimal("0.002")
    cost = price_usage(_fact(), _version(STANDARD))
    assert cost.basis == "estimated"
    assert cost.amount == Decimal("0.004")
    assert format_decimal(cost.amount) == "0.004"
    assert cost.currency == "USD"
    assert cost.rate_version == "anthropic/claude-sonnet-4@2026-01-01#r1"
    assert cost.components == {"input_uncached": Decimal("0.002"), "output": Decimal("0.002")}


def test_cache_tokens_are_priced_with_their_own_rates() -> None:
    rates = {
        "input_uncached": Decimal("2"),
        "cache_read": Decimal("0.2"),
        "cache_write": Decimal("2.5"),
        "output": Decimal("8"),
    }
    cost = price_usage(_fact(cache_read=4000, cache_write=2000), _version(rates))
    assert cost.components == {
        "input_uncached": Decimal("0.002"),
        "cache_read": Decimal("0.0008"),
        "cache_write": Decimal("0.005"),
        "output": Decimal("0.002"),
    }
    assert cost.amount == Decimal("0.0098")


def test_cache_tokens_without_a_cache_rate_stay_unpriced() -> None:
    cost = price_usage(_fact(cache_read=4000), _version(STANDARD))
    assert cost.basis == "unpriced"
    assert cost.amount is None
    assert cost.unpriced_reason == "no_rate:cache_read"
    assert cost.rate_version == "anthropic/claude-sonnet-4@2026-01-01#r1"


def test_unknown_model_is_unpriced_not_zero() -> None:
    cost = price_usage(_fact(), None)
    assert (cost.basis, cost.amount, cost.unpriced_reason) == ("unpriced", None, "no_price_version")


def test_provider_reported_cost_wins_over_the_price_table() -> None:
    cost = price_usage(_fact(provider_reported_cost="0.0123"), _version(STANDARD))
    assert (cost.basis, cost.amount, cost.rate_version) == (
        "provider_reported",
        Decimal("0.0123"),
        None,
    )


def test_line_amount_rounds_once_half_even_at_twelve_places() -> None:
    # 1 token at 0.0000005 per million = 5e-13 exactly: half-even rounds to 0 (even) at 12 places
    assert round_amount(token_cost(1, Decimal("0.0000005"))) == Decimal("0E-12")
    assert round_amount(token_cost(3, Decimal("0.0000005"))) == Decimal("0.000000000002")
    tiny = {"input_uncached": Decimal("0.0000005"), "output": Decimal("0.0000005")}
    # components 5e-13 + 5e-13 are summed exactly (1e-12) before the single rounding step
    assert price_usage(_fact(input_uncached=1, output=1), _version(tiny)).amount == Decimal(
        "0.000000000001"
    )


def test_effective_dated_version_selection() -> None:
    january = _version(STANDARD, version_id=V1)
    correction = _version(STANDARD, version_id=V2, revision=2)
    february = _version(STANDARD, version_id=V3, effective="2026-02-01T00:00:00+00:00")
    versions = [january, correction, february]
    at = datetime(2026, 1, 31, 23, 59, tzinfo=UTC)
    assert applicable_version(versions, "anthropic", "claude-sonnet-4", at) == correction
    at = datetime(2026, 2, 1, tzinfo=UTC)
    assert applicable_version(versions, "anthropic", "claude-sonnet-4", at) == february
    at = datetime(2025, 12, 31, tzinfo=UTC)
    assert applicable_version(versions, "anthropic", "claude-sonnet-4", at) is None
    assert (
        applicable_version(versions, "openai", "claude-sonnet-4", february.effective_from) is None
    )


@pytest.mark.parametrize("text", ["-1", "1e3", "0.12345678901", "abc", "1234567890"])
def test_rates_reject_invalid_text(text: str) -> None:
    with pytest.raises(ValueError, match="rate must be"):
        parse_rate(text)


def test_amount_parsing_and_formatting() -> None:
    assert parse_amount("0.004000") == Decimal("0.004000")
    assert format_decimal(Decimal("0.004000000000")) == "0.004"
    assert format_decimal(Decimal("1E+2")) == "100"
    assert format_decimal(Decimal("0E-12")) == "0"
    with pytest.raises(ValueError, match="amount must be"):
        parse_amount("-0.5")


def test_unreported_categories_are_never_priced_as_zero() -> None:
    fact = _fact(cache_read=None, cache_write=None)
    assert fact.missing_categories == ("cache_read", "cache_write")
    assert (fact.input_uncached, fact.cache_read, fact.cache_write, fact.output) == (
        1000,
        None,
        None,
        250,
    )
    cost = price_usage(fact, _version(STANDARD))
    assert (cost.basis, cost.amount, cost.currency, cost.price_version_id, cost.rate_version) == (
        "unpriced",
        None,
        None,
        None,
        None,
    )
    assert cost.unpriced_reason == "missing_tokens:cache_read,cache_write"


def test_missing_tokens_take_precedence_over_a_missing_price_version() -> None:
    cost = price_usage(_fact(input_uncached=None, output=None), None)
    assert cost.unpriced_reason == "missing_tokens:input_uncached,output"


def test_a_declared_missing_category_is_not_priced_even_with_a_count() -> None:
    payload = UsageRecordedV1.model_validate({**usage_data(), "missing_categories": ["output"]})
    fact = UsageFact.from_payload(TENANT_A, "ingestion", payload)
    assert (fact.output, fact.missing_categories) == (None, ("output",))
    assert price_usage(fact, _version(STANDARD)).unpriced_reason == "missing_tokens:output"


def test_missing_reasoning_alone_keeps_the_line_priced() -> None:
    payload = UsageRecordedV1.model_validate({**usage_data(), "missing_categories": ["reasoning"]})
    fact = UsageFact.from_payload(TENANT_A, "ingestion", payload)
    assert fact.missing_categories == ("reasoning",)
    cost = price_usage(fact, _version(STANDARD))
    assert (cost.basis, cost.amount, cost.unpriced_reason) == ("estimated", Decimal("0.004"), None)


def test_provider_reported_cost_keeps_its_currency_even_with_missing_tokens() -> None:
    fact = _fact(output=None, provider_reported_cost="0.0123", provider_reported_currency="EUR")
    cost = price_usage(fact, _version(STANDARD))
    assert (cost.basis, cost.amount, cost.currency, cost.unpriced_reason) == (
        "provider_reported",
        Decimal("0.0123"),
        "EUR",
        None,
    )
