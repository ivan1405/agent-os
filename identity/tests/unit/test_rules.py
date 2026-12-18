from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest

from agentos_identity.domain.models import Membership, RefreshToken, Session
from agentos_identity.domain.rules import (
    LastAdminError,
    NotAMemberError,
    RefreshVerdict,
    check_role_change,
    judge_refresh,
    select_membership,
)

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
NORTHWIND = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
CONTOSO = UUID("6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02")


def token(*, used: bool = False, revoked: bool = False, expired: bool = False) -> RefreshToken:
    session = Session(
        id=UUID("5e551011-0000-4000-8000-000000000001"),
        user_id=UUID("a1000000-0000-4000-8000-000000000001"),
        tenant_id=NORTHWIND,
        expires_at=NOW - timedelta(seconds=1) if expired else NOW + timedelta(hours=1),
        revoked_at=NOW - timedelta(minutes=5) if revoked else None,
    )
    return RefreshToken(
        id=UUID("7e000000-0000-4000-8000-000000000001"),
        session=session,
        used_at=NOW - timedelta(minutes=1) if used else None,
    )


@pytest.mark.parametrize(
    ("kwargs", "verdict"),
    [
        ({}, RefreshVerdict.ROTATE),
        ({"used": True}, RefreshVerdict.REUSED),
        ({"revoked": True}, RefreshVerdict.INACTIVE),
        ({"used": True, "revoked": True}, RefreshVerdict.INACTIVE),
        ({"expired": True}, RefreshVerdict.INACTIVE),
    ],
)
def test_judge_refresh(kwargs: dict[str, bool], verdict: RefreshVerdict) -> None:
    assert judge_refresh(token(**kwargs), NOW) is verdict


LINUS = [
    Membership(CONTOSO, "contoso", "Contoso Retail", "viewer"),
    Membership(NORTHWIND, "northwind", "Northwind Labs", "builder"),
]


def test_select_membership() -> None:
    assert select_membership(LINUS, None) == LINUS[0]
    assert select_membership(LINUS, NORTHWIND).role == "builder"
    assert select_membership([], None) is None
    with pytest.raises(NotAMemberError):
        select_membership(LINUS, UUID("00000000-0000-4000-8000-000000000000"))


def test_role_change_keeps_an_admin() -> None:
    check_role_change("admin", "viewer", remaining_admins=1)
    check_role_change("builder", "viewer", remaining_admins=0)
    check_role_change("admin", "admin", remaining_admins=0)
    with pytest.raises(LastAdminError):
        check_role_change("admin", "builder", remaining_admins=0)
