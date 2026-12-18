import pytest

from agentos_ingestion.domain.tokens import (
    InvalidUsageError,
    TokenCounts,
    counter,
    split_inclusive_input,
)


@pytest.mark.parametrize(
    ("raw", "expected"), [(None, None), (0, 0), (17, 17), ("42", 42), (8.0, 8)]
)
def test_counter_accepts_whole_numbers_and_keeps_missing_as_none(
    raw: object, expected: int | None
) -> None:
    assert counter(raw) == expected


@pytest.mark.parametrize("raw", [-1, 1.5, "12a", True, [3], {"n": 1}])
def test_counter_rejects_values_that_are_not_counts(raw: object) -> None:
    with pytest.raises(InvalidUsageError):
        counter(raw)


def test_missing_categories_are_published_as_null_not_zero() -> None:
    tokens = TokenCounts(input_uncached=6, cache_read=None, cache_write=None, output=15)
    assert tokens.missing == ["cache_read", "cache_write"]
    assert tokens.complete is False
    assert tokens.missing_categories == ["cache_read", "cache_write", "reasoning"]
    assert tokens.event_payload() == {
        "input_uncached": 6,
        "cache_read": None,
        "cache_write": None,
        "output": 15,
        "reasoning": None,
    }


def test_event_payload_keeps_zero_counts_and_reported_reasoning() -> None:
    zeros = TokenCounts(0, 0, 0, 0)
    assert zeros.event_payload() == {
        "input_uncached": 0,
        "cache_read": 0,
        "cache_write": 0,
        "output": 0,
        "reasoning": None,
    }
    assert (zeros.complete, zeros.missing_categories) == (True, ["reasoning"])
    assert TokenCounts(1000, 200, 0, 300, 120).event_payload() == {
        "input_uncached": 1000,
        "cache_read": 200,
        "cache_write": 0,
        "output": 300,
        "reasoning": 120,
    }
    assert TokenCounts(1000, 200, 0, 300, 120).missing_categories == []


def test_inclusive_input_is_split_into_uncached_part() -> None:
    assert split_inclusive_input(1800, 800, 0) == 1000
    assert split_inclusive_input(1800, 800, 300) == 700
    assert split_inclusive_input(100, 300, 0) == 0
    assert split_inclusive_input(1800, None, 0) is None
    assert split_inclusive_input(None, 800, 0) is None
