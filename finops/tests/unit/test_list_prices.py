from datetime import UTC, datetime

import pytest

from agentos_finops.adapters.list_prices import bundled_list_prices


@pytest.mark.parametrize(
    ("provider", "model", "listed", "rates"),
    [
        ("anthropic", "claude-opus-4-5-20251101", "claude-opus-4-5", ("5", "0.5", "6.25", "25")),
        ("anthropic", "claude-sonnet-4-20250514", "claude-sonnet-4-0", ("3", "0.3", "3.75", "15")),
        ("anthropic", "claude-haiku-4-5-20251001", "claude-haiku-4-5", ("1", "0.1", "1.25", "5")),
        ("openai", "gpt-5.1-codex-max", "gpt-5.1", ("1.25", "0.125", None, "10")),
        ("openai", "gpt-5-codex", "gpt-5", ("1.25", "0.125", None, "10")),
        ("github-copilot", "claude-sonnet-4.5", "claude-sonnet-4-5", ("3", "0.3", "3.75", "15")),
        ("github-copilot", "gpt-5-mini", "gpt-5-mini", ("0.25", "0.025", None, "2")),
    ],
)
def test_coding_agent_models_have_a_list_price(
    provider: str, model: str, listed: str, rates: tuple[str | None, ...]
) -> None:
    match = bundled_list_prices().lookup(provider, model)
    assert match is not None
    assert match.id == listed
    (price,) = match.prices
    assert price.effective_from == datetime(2020, 1, 1, tzinfo=UTC)
    assert (
        tuple(
            None if price.rates[category] is None else str(price.rates[category])
            for category in ("input_uncached", "cache_read", "cache_write", "output")
        )
        == rates
    )


def test_a_list_price_change_becomes_a_dated_price() -> None:
    match = bundled_list_prices().lookup("openai", "o3")
    assert match is not None
    assert [
        (p.effective_from.date().isoformat(), str(p.rates["input_uncached"])) for p in match.prices
    ] == [
        ("2020-01-01", "10"),
        ("2025-06-10", "2"),
    ]


@pytest.mark.parametrize(
    ("provider", "model"),
    [
        ("anthropic", "claude-next"),
        ("local", "deterministic"),
        ("openai", "claude-sonnet-4-5"),
        ("azure", "gpt-5"),
    ],
)
def test_unknown_models_and_other_providers_have_no_list_price(provider: str, model: str) -> None:
    assert bundled_list_prices().lookup(provider, model) is None
