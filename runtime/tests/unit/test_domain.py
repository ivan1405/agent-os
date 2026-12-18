from decimal import Decimal

import pytest

from agentos_runtime.application.cursors import CursorCodec, InvalidCursor
from agentos_runtime.config import PACKAGE_DIR
from agentos_runtime.domain.definition import AgentDefinition, DefinitionError
from agentos_runtime.domain.pricing import RateCard, Tokens, money
from agentos_runtime.domain.runs import ErrorCode, RunError, RunStatus, usage_id_for

RATES = RateCard.load(PACKAGE_DIR / "data" / "rates.json")


def test_brief_cost_arithmetic_is_exact() -> None:
    pricing = RATES.price("local", "sim-small", Tokens(input_uncached=1000, output=250))
    assert pricing.status == "priced"
    assert pricing.rate_version == "runtime-sim-2026-12-01"
    assert pricing.estimated_cost == Decimal("0.004")
    assert money(pricing.estimated_cost) == "0.004000"


def test_cache_categories_use_their_own_rates() -> None:
    tokens = Tokens(input_uncached=1, cache_read=1_000_000, cache_write=10, output=3)
    pricing = RATES.price("local", "sim-small", tokens)
    # 1*2 + 1e6*0.20 + 10*2.50 + 3*8 = 200051 USD-per-million units
    assert pricing.estimated_cost == Decimal("0.200051")
    assert money(Decimal("0.000000000001")) == "0.000000000001"
    assert money(Decimal("12")) == "12.000000"


def test_unknown_model_is_missing_rate_and_no_usage_is_unpriced() -> None:
    missing = RATES.price("openai", "gpt-test", Tokens(input_uncached=10))
    assert (missing.status, missing.rate_version, missing.estimated_cost) == (
        "missing_rate",
        "runtime-sim-2026-12-01",
        None,
    )
    unpriced = RATES.price("local", "sim-small", None)
    assert (unpriced.status, unpriced.rate_version, unpriced.estimated_cost) == (
        "unpriced",
        None,
        None,
    )


def test_rate_card_rejects_other_currencies() -> None:
    with pytest.raises(ValueError, match="USD"):
        RateCard.from_json({"version": "x", "currency": "EUR", "models": {}})


def test_definition_parses_and_clamps_limits() -> None:
    definition = AgentDefinition.parse(
        {
            "name": "Catalog helper",
            "instructions": "Answer briefly.",
            "model": {"provider": "local", "model": "sim-small"},
            "tools": ["catalog.search"],
            "input_schema": {"type": "object"},
            "limits": {"timeout_ms": 10, "max_output_tokens": 999_999},
        }
    )
    assert definition.tools == ("catalog.search",)
    assert definition.limits.timeout_ms == 1_000
    assert definition.limits.max_output_tokens == 32_768
    assert definition.limits.max_steps == 4


@pytest.mark.parametrize(
    "data",
    [
        {"name": "x", "instructions": "y"},
        {"name": "x", "instructions": "y", "model": {"provider": "local"}},
        {
            "name": "x",
            "instructions": "y",
            "model": {"provider": "local", "model": "sim-small"},
            "limits": {"timeout_ms": "fast"},
        },
    ],
)
def test_malformed_definitions_are_rejected(data: dict[str, object]) -> None:
    with pytest.raises(DefinitionError):
        AgentDefinition.parse(data)


def test_run_vocabulary() -> None:
    assert [status.terminal for status in RunStatus] == [False, False, True, True, True, True]
    assert usage_id_for("run_" + "a" * 32, 3) == "native:run_" + "a" * 32 + ":step_3"
    assert RunError(ErrorCode.PROVIDER_OUTCOME_UNKNOWN).message == (
        "The model provider may have processed the request; it was not retried."
    )


def test_cursor_round_trip_and_binding() -> None:
    codec = CursorCodec("synthetic-secret")
    token = codec.encode({"k": "usage", "t": "tenant-a", "s": 5})
    assert codec.decode(token, kind="usage", binding={"t": "tenant-a"})["s"] == 5
    with pytest.raises(InvalidCursor):
        codec.decode(token, kind="usage", binding={"t": "tenant-b"})
    with pytest.raises(InvalidCursor):
        codec.decode(token, kind="runs", binding={"t": "tenant-a"})
    with pytest.raises(InvalidCursor):
        CursorCodec("other-secret").decode(token, kind="usage", binding={"t": "tenant-a"})
    body, _, signature = token.partition(".")
    with pytest.raises(InvalidCursor):
        codec.decode(body[:-2] + "AA." + signature, kind="usage", binding={})
