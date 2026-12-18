"""License grants and plans. Effective status is always computed against the current time."""

import re
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal, InvalidOperation
from typing import Literal
from uuid import UUID

GrantStatus = Literal["active", "suspended", "revoked", "expired"]
Decision = Literal["active", "none", "expired", "suspended", "revoked"]
StatusAction = Literal["suspend", "revoke", "reactivate"]
AuditAction = Literal[
    "plan_created",
    "plan_updated",
    "granted",
    "updated",
    "suspended",
    "revoked",
    "reactivated",
    "expired",
]

_LIMIT_KEY = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
MAX_LIMITS = 32
MAX_LIMIT_INTEGER_DIGITS = 18
MAX_LIMIT_FRACTION_DIGITS = 10
Limits = dict[str, Decimal]


@dataclass(frozen=True, slots=True)
class Plan:
    id: str
    name: str
    description: str
    entitlements: tuple[str, ...]
    limits: Limits
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class Grant:
    id: UUID
    tenant_id: UUID
    entitlement: str
    plan_id: str | None
    status: GrantStatus
    valid_from: datetime | None
    valid_until: datetime | None
    limits: Limits
    reason: str | None
    created_at: datetime
    updated_at: datetime
    created_by: str
    updated_by: str

    def effective_status(self, now: datetime) -> Decision:
        if self.status != "active":
            return self.status
        if self.valid_until is not None and now >= self.valid_until:
            return "expired"
        if self.valid_from is not None and now < self.valid_from:
            return "none"
        return "active"


@dataclass(frozen=True, slots=True)
class AuditEntry:
    id: UUID
    occurred_at: datetime
    actor: str
    action: AuditAction
    tenant_id: UUID | None
    grant_id: UUID | None
    plan_id: str | None
    entitlement: str | None
    from_status: str | None
    to_status: str | None
    reason: str | None
    details: dict[str, object] = field(default_factory=dict)
    seq: int | None = None


class InvalidTransitionError(Exception):
    pass


class InvalidLicenseError(ValueError):
    pass


_ALLOWED_FROM: dict[StatusAction, frozenset[Decision]] = {
    "suspend": frozenset({"active", "none"}),
    "revoke": frozenset({"active", "none", "suspended", "expired"}),
    "reactivate": frozenset({"suspended", "revoked", "expired"}),
}
_TARGET: dict[StatusAction, GrantStatus] = {
    "suspend": "suspended",
    "revoke": "revoked",
    "reactivate": "active",
}


def check_window(valid_from: datetime | None, valid_until: datetime | None) -> None:
    if valid_from is not None and valid_until is not None and valid_until <= valid_from:
        raise InvalidLicenseError("valid_until must be after valid_from")


def transition(
    grant: Grant, action: StatusAction, now: datetime, valid_until: datetime | None
) -> GrantStatus:
    """The stored status after `action`, or InvalidTransitionError.

    Reactivating needs a validity window that is still open: pass a new `valid_until` when the
    current one has passed.
    """
    current = grant.effective_status(now)
    if current not in _ALLOWED_FROM[action]:
        raise InvalidTransitionError(f"cannot {action} a grant that is {current}")
    if action == "reactivate":
        until = valid_until if valid_until is not None else grant.valid_until
        if until is not None and until <= now:
            raise InvalidLicenseError("reactivation needs a valid_until in the future")
        check_window(grant.valid_from, until)
    return _TARGET[action]


def parse_limits(raw: Mapping[str, object]) -> Limits:
    """Limits are non-negative decimals keyed by snake_case names (money in USD, counts)."""
    if len(raw) > MAX_LIMITS:
        raise InvalidLicenseError(f"at most {MAX_LIMITS} limits are allowed")
    limits: Limits = {}
    for key, value in raw.items():
        if not _LIMIT_KEY.match(key):
            raise InvalidLicenseError(f"invalid limit name {key!r}")
        if isinstance(value, bool) or not isinstance(value, str | int | Decimal):
            raise InvalidLicenseError(f"limit {key} must be a decimal string")
        try:
            number = Decimal(str(value))
        except InvalidOperation:
            raise InvalidLicenseError(f"limit {key} must be a decimal string") from None
        if not number.is_finite() or number < 0:
            raise InvalidLicenseError(f"limit {key} must be a non-negative decimal")
        exponent = number.as_tuple().exponent
        if (
            not isinstance(exponent, int)
            or number.adjusted() >= MAX_LIMIT_INTEGER_DIGITS
            or -exponent > MAX_LIMIT_FRACTION_DIGITS
        ):
            raise InvalidLicenseError(
                f"limit {key} allows at most {MAX_LIMIT_INTEGER_DIGITS} integer and "
                f"{MAX_LIMIT_FRACTION_DIGITS} fraction digits"
            )
        limits[key] = number
    return limits


def render_limits(limits: Mapping[str, Decimal]) -> dict[str, str]:
    return {key: format(value, "f") for key, value in sorted(limits.items())}


def effective_limits(plan: Plan | None, grant: Grant) -> Limits:
    """Grant limits override the plan's defaults."""
    return {**(plan.limits if plan else {}), **grant.limits}
