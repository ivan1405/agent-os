"""Metric definitions. Every rate carries its denominator; no data is never reported as zero.

- Success rate = succeeded / (succeeded + failed + timed_out). Cancelled runs are reported
  separately and excluded from the denominator. A ratio with denominator 0 is null.
  Ratios are decimal strings rounded half-even to 4 places.
- Latency is `finished_at - started_at` of completed runs in milliseconds. p95 is the
  nearest-rank percentile (an observed value): the smallest duration with at least 95% of
  durations at or below it. It is null when there are no runs.
- Telemetry for a source is "no_telemetry" until the first event from that source has been
  received for the tenant, "idle" when telemetry exists but the window has no records
  (zero activity), and "active" otherwise.
"""

import math
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta
from decimal import ROUND_HALF_EVEN, Decimal
from typing import Literal

TelemetryState = Literal["active", "idle", "no_telemetry"]
BucketState = Literal["observed", "partial", "no_telemetry"]
Interval = Literal["hour", "day"]
RATIO_QUANTUM = Decimal("0.0001")
MAX_BUCKETS = 1000


def ratio(numerator: int, denominator: int) -> Decimal | None:
    if denominator == 0:
        return None
    return (Decimal(numerator) / Decimal(denominator)).quantize(
        RATIO_QUANTUM, rounding=ROUND_HALF_EVEN
    )


def success_denominator(succeeded: int, failed: int, timed_out: int) -> int:
    return succeeded + failed + timed_out


def nearest_rank(values: Sequence[int], percentile: float) -> int | None:
    if not values:
        return None
    ordered = sorted(values)
    rank = max(math.ceil(percentile * len(ordered)), 1)
    return ordered[rank - 1]


def telemetry_state(
    first_event_at: datetime | None, records_in_window: int, until_at: datetime
) -> TelemetryState:
    if first_event_at is None or first_event_at >= until_at:
        return "no_telemetry"
    return "active" if records_in_window > 0 else "idle"


def floor_to(moment: datetime, interval: Interval) -> datetime:
    moment = moment.astimezone(UTC)
    if interval == "hour":
        return moment.replace(minute=0, second=0, microsecond=0)
    return moment.replace(hour=0, minute=0, second=0, microsecond=0)


def bucket_starts(from_at: datetime, until_at: datetime, interval: Interval) -> list[datetime]:
    step = timedelta(hours=1) if interval == "hour" else timedelta(days=1)
    starts: list[datetime] = []
    current = floor_to(from_at, interval)
    while current < until_at:
        starts.append(current)
        if len(starts) > MAX_BUCKETS:
            raise ValueError(f"at most {MAX_BUCKETS} buckets")
        current += step
    return starts


def bucket_state(
    start: datetime,
    end: datetime,
    first_event_at: datetime | None,
    skipped_days: set[date],
) -> BucketState:
    """`partial` when usage for a day in the bucket was skipped (tenant not licensed then)."""
    if first_event_at is None or end <= first_event_at:
        return "no_telemetry"
    day = start.date()
    while datetime.combine(day, datetime.min.time(), UTC) < end:
        if day in skipped_days:
            return "partial"
        day += timedelta(days=1)
    return "observed"
