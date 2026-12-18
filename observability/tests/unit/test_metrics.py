from datetime import UTC, date, datetime, timedelta
from decimal import Decimal

import pytest

from agentos_observability.domain.events import duration_ms
from agentos_observability.domain.metrics import (
    bucket_starts,
    bucket_state,
    nearest_rank,
    ratio,
    success_denominator,
    telemetry_state,
)


def at(day: int, hour: int = 0, minute: int = 0) -> datetime:
    return datetime(2026, 12, day, hour, minute, tzinfo=UTC)


@pytest.mark.parametrize(
    ("numerator", "denominator", "expected"),
    [
        (1, 2, Decimal("0.5000")),
        (2, 3, Decimal("0.6667")),
        (1, 3, Decimal("0.3333")),
        (1, 32, Decimal("0.0312")),
        (3, 32, Decimal("0.0938")),
        (4, 4, Decimal("1.0000")),
        (0, 4, Decimal("0.0000")),
    ],
)
def test_ratio_rounds_half_even_to_four_places(
    numerator: int, denominator: int, expected: Decimal
) -> None:
    assert ratio(numerator, denominator) == expected


def test_ratio_without_denominator_is_unknown_not_zero() -> None:
    assert ratio(0, 0) is None


def test_success_denominator_excludes_cancelled_runs() -> None:
    assert success_denominator(succeeded=2, failed=1, timed_out=1) == 4


@pytest.mark.parametrize(
    ("values", "percentile", "expected"),
    [
        ([500, 1000, 2000, 3000, 30000], 0.95, 30000),
        (list(range(1, 21)), 0.95, 19),
        (list(range(1, 101)), 0.95, 95),
        ([2000, 1000], 0.95, 2000),
        ([7], 0.95, 7),
        ([4, 1, 3, 2], 0.5, 2),
    ],
)
def test_nearest_rank_returns_an_observed_value(
    values: list[int], percentile: float, expected: int
) -> None:
    assert nearest_rank(values, percentile) == expected


def test_nearest_rank_of_nothing_is_unknown() -> None:
    assert nearest_rank([], 0.95) is None


def test_telemetry_state_separates_missing_from_idle() -> None:
    until = at(15)
    assert telemetry_state(None, 0, until) == "no_telemetry"
    assert telemetry_state(at(15), 0, until) == "no_telemetry"
    assert telemetry_state(at(10), 0, until) == "idle"
    assert telemetry_state(at(10), 3, until) == "active"


def test_bucket_starts_align_to_utc_boundaries() -> None:
    assert bucket_starts(at(10, 5, 30), at(12), "day") == [at(10), at(11)]
    assert bucket_starts(at(10, 9, 30), at(10, 11), "hour") == [at(10, 9), at(10, 10)]
    with pytest.raises(ValueError, match="at most 1000 buckets"):
        bucket_starts(at(1), at(1) + timedelta(hours=1001), "hour")


def test_bucket_state() -> None:
    first = at(10, 9)
    assert bucket_state(at(9), at(10), first, set()) == "no_telemetry"
    assert bucket_state(at(9), at(10), None, set()) == "no_telemetry"
    assert bucket_state(at(10), at(11), first, set()) == "observed"
    assert bucket_state(at(10), at(11), first, {date(2026, 12, 10)}) == "partial"
    assert bucket_state(at(10, 9), at(10, 10), first, {date(2026, 12, 10)}) == "partial"
    assert bucket_state(at(11), at(12), first, {date(2026, 12, 10)}) == "observed"


def test_duration_in_milliseconds() -> None:
    assert duration_ms(at(10), at(10) + timedelta(seconds=2, microseconds=500_999)) == 2500
    assert duration_ms(at(10), at(11, 0, 1)) == 86_460_000
