from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from uuid import UUID

from agentos_auth import Principal
from agentos_service_kit import ApiError

from agentos_identity.adapters.cursors import Cursors
from agentos_identity.adapters.store import IdentityStore, IdentityTx
from agentos_identity.domain.models import Member, Role, TenantSummary
from agentos_identity.domain.rules import LastAdminError, check_role_change


@dataclass(frozen=True)
class Page[T]:
    items: list[T]
    next_cursor: str | None


def _tenant(principal: Principal) -> UUID:
    if principal.tenant_id is None:
        raise ApiError(403, "forbidden", "Select a tenant first.")
    return principal.tenant_id


async def _require_current_admin(tx: IdentityTx, tenant_id: UUID, principal: Principal) -> None:
    """Admin writes re-check the stored membership, so a demotion applies before tokens expire."""
    actor = await tx.member_for_update(tenant_id, principal.user_id)
    if actor is None or actor.role != "admin":
        raise ApiError(403, "forbidden", "Only tenant admins can do this.")


class Administration:
    def __init__(self, store: IdentityStore, cursors: Cursors) -> None:
        self._store = store
        self._cursors = cursors

    async def members(self, principal: Principal, cursor: str | None, limit: int) -> Page[Member]:
        tenant_id = _tenant(principal)
        scope = f"members:{tenant_id}"
        after: tuple[str, UUID] | None = None
        if cursor:
            position = self._cursors.decode(scope, cursor)
            try:
                after = (position[0], UUID(position[1]))
            except (IndexError, ValueError):
                raise ApiError(400, "bad_request", "The cursor is invalid.") from None
        async with self._store.transaction() as tx:
            rows = await tx.members(tenant_id, after, limit + 1)
        items = rows[:limit]
        next_cursor = None
        if len(rows) > limit:
            last = items[-1]
            next_cursor = self._cursors.encode(scope, [last.email, str(last.user_id)])
        return Page(items, next_cursor)

    async def change_role(self, principal: Principal, user_id: UUID, role: Role) -> Member:
        tenant_id = _tenant(principal)
        async with self._store.transaction() as tx:
            remaining = await tx.other_admins(tenant_id, user_id)
            await _require_current_admin(tx, tenant_id, principal)
            member = await tx.member_for_update(tenant_id, user_id)
            if member is None:
                raise ApiError(404, "not_found", "Member not found.")
            try:
                check_role_change(member.role, role, remaining)
            except LastAdminError:
                raise ApiError(409, "conflict", "A tenant needs at least one admin.") from None
            await tx.set_role(tenant_id, user_id, role)
        return Member(member.user_id, member.email, member.name, role, member.joined_at)

    async def tenants(self, cursor: str | None, limit: int) -> Page[TenantSummary]:
        after = self._cursors.decode("tenants", cursor)[0] if cursor else None
        async with self._store.transaction() as tx:
            rows = await tx.tenants(after, limit + 1)
        items = rows[:limit]
        next_cursor = None
        if len(rows) > limit:
            next_cursor = self._cursors.encode("tenants", [items[-1].slug])
        return Page(items, next_cursor)

    async def approval_requirements(self, principal: Principal) -> tuple[UUID, list[str]]:
        tenant_id = _tenant(principal)
        async with self._store.transaction() as tx:
            return tenant_id, sorted(await tx.approval_requirements(tenant_id))

    async def set_approval_requirements(
        self, principal: Principal, actions: Sequence[str]
    ) -> tuple[UUID, list[str]]:
        tenant_id = _tenant(principal)
        canonical = sorted(set(actions))
        async with self._store.transaction() as tx:
            await _require_current_admin(tx, tenant_id, principal)
            await tx.set_approval_requirements(
                tenant_id, canonical, principal.user_id, datetime.now(UTC)
            )
        return tenant_id, canonical

    async def tenant_approval_requirements(self, tenant_id: UUID) -> list[str]:
        async with self._store.transaction() as tx:
            if not await tx.tenant_exists(tenant_id):
                raise ApiError(404, "not_found", "Tenant not found.")
            return sorted(await tx.approval_requirements(tenant_id))
