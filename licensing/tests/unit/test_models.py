from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from uuid import UUID

import pytest

from agentos_licensing.domain.models import (
    Grant,
    InvalidLicenseError,
    InvalidTransitionError,
    Plan,
    check_window,
    effective_limits,
    parse_limits,
    render_limits,
    transition,
)

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
GRANT = Grant(
    id=UUID("5d6c1f0e-0000-4000-8000-000000000001"),
    tenant_id=UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01"),
    entitlement="finops",
    plan_id=None,
    status="active",
    valid_from=None,
    valid_until=None,
    limits={},
    reason=None,
    created_at=NOW,
    updated_at=NOW,
    created_by="user:a",
    updated_by="user:a",
)


@pytest.mark.parametrize(
    ("status", "valid_from", "valid_until", "expected"),
    [
        ("active", None, None, "active"),
        ("active", NOW - timedelta(days=1), NOW + timedelta(days=1), "active"),
        ("active", NOW + timedelta(seconds=1), None, "none"),
        ("active", None, NOW, "expired"),
        ("active", None, NOW - timedelta(seconds=1), "expired"),
        ("suspended", None, None, "suspended"),
        ("revoked", None, NOW + timedelta(days=1), "revoked"),
        ("expired", None, NOW - timedelta(days=1), "expired"),
    ],
)
def test_effective_status(
    status: str, valid_from: datetime | None, valid_until: datetime | None, expected: str
) -> None:
    grant = replace(GRANT, status=status, valid_from=valid_from, valid_until=valid_until)  # type: ignore[arg-type]
    assert grant.effective_status(NOW) == expected


@pytest.mark.parametrize(
    ("status", "valid_until", "action", "expected"),
    [
        ("active", None, "suspend", "suspended"),
        ("active", None, "revoke", "revoked"),
        ("suspended", None, "revoke", "revoked"),
        ("suspended", None, "reactivate", "active"),
        ("revoked", None, "reactivate", "active"),
        ("expired", None, "revoke", "revoked"),
        ("active", NOW - timedelta(hours=1), "revoke", "revoked"),
    ],
)
def test_allowed_transitions(
    status: str, valid_until: datetime | None, action: str, expected: str
) -> None:
    grant = replace(GRANT, status=status, valid_until=valid_until)  # type: ignore[arg-type]
    assert transition(grant, action, NOW, None) == expected  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("status", "action"),
    [
        ("active", "reactivate"),
        ("suspended", "suspend"),
        ("revoked", "suspend"),
        ("revoked", "revoke"),
        ("expired", "suspend"),
    ],
)
def test_rejected_transitions(status: str, action: str) -> None:
    grant = replace(GRANT, status=status)  # type: ignore[arg-type]
    with pytest.raises(InvalidTransitionError):
        transition(grant, action, NOW, None)  # type: ignore[arg-type]


def test_reactivating_an_expired_grant_needs_a_future_end() -> None:
    expired = replace(GRANT, status="expired", valid_until=NOW - timedelta(days=1))
    with pytest.raises(InvalidLicenseError, match="valid_until in the future"):
        transition(expired, "reactivate", NOW, None)
    with pytest.raises(InvalidLicenseError):
        transition(expired, "reactivate", NOW, NOW)
    assert transition(expired, "reactivate", NOW, NOW + timedelta(days=30)) == "active"


def test_window_must_be_ordered() -> None:
    check_window(NOW, NOW + timedelta(seconds=1))
    check_window(None, NOW)
    with pytest.raises(InvalidLicenseError):
        check_window(NOW, NOW)


def test_limits_keep_decimal_scale_and_reject_bad_values() -> None:
    limits = parse_limits({"monthly_budget_usd": "1000.00", "max_agents": 50, "rate": "1E+3"})
    assert limits == {
        "monthly_budget_usd": Decimal("1000.00"),
        "max_agents": Decimal(50),
        "rate": Decimal(1000),
    }
    assert render_limits(limits) == {
        "max_agents": "50",
        "monthly_budget_usd": "1000.00",
        "rate": "1000",
    }
    for bad in (
        {"Budget": "1"},
        {"budget": "-1"},
        {"budget": "NaN"},
        {"budget": "Infinity"},
        {"budget": "ten"},
        {"budget": True},
        {"budget": 1.5},
        {"budget": "1E+1000000"},
        {"budget": "1000000000000000000"},
        {"budget": "0.00000000001"},
    ):
        with pytest.raises(InvalidLicenseError):
            parse_limits(bad)
    widest = parse_limits({"budget": "999999999999999999.9999999999"})
    assert render_limits(widest) == {"budget": "999999999999999999.9999999999"}
    with pytest.raises(InvalidLicenseError, match="at most 32"):
        parse_limits({f"limit_{index}": "1" for index in range(33)})


def test_grant_limits_override_plan_defaults() -> None:
    plan = Plan(
        id="team",
        name="Team",
        description="",
        entitlements=("finops",),
        limits={"max_agents": Decimal(10), "monthly_budget_usd": Decimal("100.00")},
        created_at=NOW,
        updated_at=NOW,
    )
    grant = replace(GRANT, plan_id="team", limits={"max_agents": Decimal(25)})
    assert effective_limits(plan, grant) == {
        "max_agents": Decimal(25),
        "monthly_budget_usd": Decimal("100.00"),
    }
    assert effective_limits(None, grant) == {"max_agents": Decimal(25)}
