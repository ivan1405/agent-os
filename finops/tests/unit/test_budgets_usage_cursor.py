from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from pydantic import ValidationError

from agentos_finops.adapters.cursor import CursorCodec, InvalidCursorError
from agentos_finops.domain.budgets import (
    crossed_thresholds,
    month_bounds,
    month_of,
    utilization_percent,
)
from agentos_finops.domain.usage import UsageFact, UsageRecordedV1
from tests.conftest import TENANT_A, TENANT_B, usage_data


def test_month_bounds_are_utc_calendar_months() -> None:
    assert month_bounds("2026-12") == (
        datetime(2026, 12, 1, tzinfo=UTC),
        datetime(2027, 1, 1, tzinfo=UTC),
    )
    assert month_of(datetime.fromisoformat("2026-12-31T23:30:00-02:00")) == "2027-01"


def test_threshold_crossing_and_utilization() -> None:
    limit = Decimal("0.01")
    assert crossed_thresholds(limit, Decimal("0.004"), [50, 80, 100]) == []
    assert crossed_thresholds(limit, Decimal("0.005"), [100, 50, 80]) == [50]
    assert crossed_thresholds(limit, Decimal("0.012"), [50, 80, 100, 120]) == [50, 80, 100, 120]
    assert utilization_percent(limit, Decimal("0.004")) == Decimal("40.00")
    assert utilization_percent(Decimal("3"), Decimal("1")) == Decimal("33.33")


def test_usage_payload_maps_to_tenant_scoped_fact() -> None:
    payload = UsageRecordedV1.model_validate(
        usage_data(kind="claude_code", agent_id=None, provider_reported_cost="0.5")
    )
    fact = UsageFact.from_payload(TENANT_B, "ingestion", payload)
    assert (fact.tenant_id, fact.usage_id, fact.source_kind, fact.producer) == (
        TENANT_B,
        "native:run-0001:step-1",
        "claude_code",
        "ingestion",
    )
    assert fact.session_id == "session-0001"
    assert fact.provider_reported_cost == Decimal("0.5")
    assert fact.billable_tokens() == {
        "input_uncached": 1000,
        "cache_read": 0,
        "cache_write": 0,
        "output": 250,
    }


@pytest.mark.parametrize(
    "change",
    [
        {"tokens": {"input_uncached": -1, "cache_read": 0, "cache_write": 0, "output": 0}},
        {"occurred_at": "2026-12-10T09:00:00"},
        {"usage_id": ""},
        {"source": {"kind": "browser"}},
    ],
)
def test_invalid_usage_payloads_are_rejected(change: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        UsageRecordedV1.model_validate({**usage_data(), **change})


def test_cursor_is_bound_to_tenant_and_query() -> None:
    codec = CursorCodec("secret", "finops.cursor.v1")
    token = codec.encode(TENANT_A, "cost-lines:abc", {"u": "usage-9"})
    assert codec.decode(token, TENANT_A, "cost-lines:abc") == {"u": "usage-9"}
    with pytest.raises(InvalidCursorError, match="another tenant"):
        codec.decode(token, TENANT_B, "cost-lines:abc")
    with pytest.raises(InvalidCursorError, match="another tenant or query"):
        codec.decode(token, TENANT_A, "cost-lines:other")
    with pytest.raises(InvalidCursorError, match="signature"):
        CursorCodec("other-secret", "finops.cursor.v1").decode(token, TENANT_A, "cost-lines:abc")
    body, _, signature = token.partition(".")
    with pytest.raises(InvalidCursorError):
        codec.decode(f"{body[:-2]}xx.{signature}", TENANT_A, "cost-lines:abc")
    assert UUID(str(TENANT_A))


def test_series_periods_start_on_utc_days_mondays_and_month_starts() -> None:
    from datetime import UTC, date, datetime

    from agentos_finops.application.costs import periods

    start, end = datetime(2026, 11, 28, tzinfo=UTC), datetime(2027, 1, 2, tzinfo=UTC)
    assert periods(start, end, "month") == [date(2026, 11, 1), date(2026, 12, 1), date(2027, 1, 1)]
    assert periods(start, end, "week")[:2] == [date(2026, 11, 23), date(2026, 11, 30)]
    assert len(periods(start, end, "day")) == 35
