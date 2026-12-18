"""Pure identity rules: refresh rotation, tenant selection and role changes."""

from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from uuid import UUID

from agentos_identity.domain.models import Membership, RefreshToken, Role


class RefreshVerdict(StrEnum):
    ROTATE = "rotate"
    REUSED = "reused"
    INACTIVE = "inactive"


def judge_refresh(token: RefreshToken, now: datetime) -> RefreshVerdict:
    """A refresh token is single use. Presenting a used one means it leaked: revoke the family."""
    if not token.session.active(now):
        return RefreshVerdict.INACTIVE
    if token.used_at is not None:
        return RefreshVerdict.REUSED
    return RefreshVerdict.ROTATE


class NotAMemberError(Exception):
    pass


def select_membership(
    memberships: Sequence[Membership], requested: UUID | None
) -> Membership | None:
    """The requested tenant, or the first membership; None only for users without memberships."""
    if requested is not None:
        for membership in memberships:
            if membership.tenant_id == requested:
                return membership
        raise NotAMemberError(str(requested))
    return memberships[0] if memberships else None


class LastAdminError(Exception):
    pass


def check_role_change(current: Role, new: Role, remaining_admins: int) -> None:
    """A tenant always keeps at least one admin. `remaining_admins` excludes the changed member."""
    if current == "admin" and new != "admin" and remaining_admins == 0:
        raise LastAdminError
