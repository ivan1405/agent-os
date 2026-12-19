"""Plans, grants and entitlement decisions. Every mutation writes audit and event in one tx."""

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from uuid import UUID, uuid4

from agentos_messaging import EventEnvelope
from agentos_service_kit import ApiError
from agentos_service_kit.correlation import current_correlation_id

from agentos_licensing import SERVICE_ID
from agentos_licensing.adapters.catalog import Catalog, LicensableModule
from agentos_licensing.adapters.cursors import Cursors
from agentos_licensing.adapters.store import LicensingStore, LicensingTx
from agentos_licensing.domain.models import (
    AuditAction,
    AuditEntry,
    Decision,
    Grant,
    InvalidLicenseError,
    InvalidTransitionError,
    Limits,
    Plan,
    StatusAction,
    check_window,
    effective_limits,
    render_limits,
    transition,
)

SYSTEM_ACTOR = "system:licensing"


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class PlanDraft:
    name: str
    description: str
    entitlements: tuple[str, ...]
    limits: Limits


@dataclass(frozen=True, slots=True)
class GrantDraft:
    tenant_id: UUID
    entitlement: str
    plan_id: str | None
    valid_from: datetime | None
    valid_until: datetime | None
    limits: Limits
    reason: str | None


@dataclass(frozen=True, slots=True)
class GrantChanges:
    """Only the fields named in `provided` change."""

    provided: frozenset[str]
    plan_id: str | None = None
    valid_from: datetime | None = None
    valid_until: datetime | None = None
    limits: Limits | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class EntitlementView:
    entitlement: str
    name: str
    status: Decision
    valid_from: datetime | None
    valid_until: datetime | None
    limits: Limits
    plan: Plan | None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _event_status(grant: Grant, now: datetime) -> str:
    status = grant.effective_status(now)
    return "active" if status == "none" else status


def license_changed(grant: Grant, status: str, actor: str, now: datetime) -> EventEnvelope:
    return EventEnvelope.new(
        "license.changed.v1",
        producer=SERVICE_ID,
        tenant_id=grant.tenant_id,
        correlation_id=current_correlation_id(),
        occurred_at=now,
        data={
            "grant_id": str(grant.id),
            "entitlement": grant.entitlement,
            "status": status,
            "valid_from": _iso(grant.valid_from),
            "valid_until": _iso(grant.valid_until),
            "changed_by": actor,
        },
    )


def _invalid(field: str, issue: str) -> ApiError:
    return ApiError(
        422,
        "validation_failed",
        "The request is invalid.",
        details=[{"field": field, "issue": issue}],
    )


_GRANT_NOT_FOUND = ("not_found", "The grant does not exist.")
_PAST_TENSE: dict[StatusAction, AuditAction] = {
    "suspend": "suspended",
    "revoke": "revoked",
    "reactivate": "reactivated",
}


class LicensingService:
    def __init__(
        self,
        store: LicensingStore,
        catalog: Catalog,
        cursors: Cursors,
        clock: Callable[[], datetime] = utcnow,
    ) -> None:
        self._store = store
        self._catalog = catalog
        self._cursors = cursors
        self._clock = clock

    def modules(self) -> tuple[LicensableModule, ...]:
        return self._catalog.modules

    def effective_status(self, grant: Grant) -> Decision:
        return grant.effective_status(self._clock())

    def _require_licensable(self, entitlements: Sequence[str], field: str) -> None:
        unknown = sorted(set(entitlements) - set(self._catalog.entitlements))
        if unknown:
            raise _invalid(field, f"not a licensable module: {', '.join(unknown)}")

    # Plans -----------------------------------------------------------------------------------

    async def plans(self) -> list[Plan]:
        async with self._store.transaction() as tx:
            return await tx.plans()

    async def create_plan(self, actor: str, plan_id: str, draft: PlanDraft) -> Plan:
        self._require_licensable(draft.entitlements, "entitlements")
        now = self._clock()
        plan = Plan(
            id=plan_id,
            name=draft.name,
            description=draft.description,
            entitlements=tuple(sorted(set(draft.entitlements))),
            limits=draft.limits,
            created_at=now,
            updated_at=now,
        )
        async with self._store.transaction() as tx:
            if not await tx.insert_plan(plan):
                raise ApiError(409, "conflict", "A plan with this id already exists.")
            await self._audit_plan(tx, actor, "plan_created", plan, now)
        return plan

    async def update_plan(self, actor: str, plan_id: str, draft: PlanDraft) -> Plan:
        self._require_licensable(draft.entitlements, "entitlements")
        now = self._clock()
        async with self._store.transaction() as tx:
            current = await tx.plan(plan_id, for_update=True)
            if current is None:
                raise ApiError(404, "not_found", "The plan does not exist.")
            plan = replace(
                current,
                name=draft.name,
                description=draft.description,
                entitlements=tuple(sorted(set(draft.entitlements))),
                limits=draft.limits,
                updated_at=now,
            )
            await tx.save_plan(plan)
            await self._audit_plan(tx, actor, "plan_updated", plan, now)
        return plan

    async def _audit_plan(
        self, tx: LicensingTx, actor: str, action: AuditAction, plan: Plan, now: datetime
    ) -> None:
        await tx.add_audit(
            AuditEntry(
                id=uuid4(),
                occurred_at=now,
                actor=actor,
                action=action,
                tenant_id=None,
                grant_id=None,
                plan_id=plan.id,
                entitlement=None,
                from_status=None,
                to_status=None,
                reason=None,
                details={
                    "entitlements": list(plan.entitlements),
                    "limits": render_limits(plan.limits),
                },
            )
        )

    # Grants ----------------------------------------------------------------------------------

    async def _check_plan(self, tx: LicensingTx, plan_id: str | None, entitlement: str) -> None:
        if plan_id is None:
            return
        plan = await tx.plan(plan_id)
        if plan is None:
            raise _invalid("plan_id", "unknown plan")
        if entitlement not in plan.entitlements:
            raise _invalid("plan_id", "the plan does not include this module")

    async def create_grant(self, actor: str, draft: GrantDraft) -> Grant:
        self._require_licensable([draft.entitlement], "entitlement")
        now = self._clock()
        try:
            check_window(draft.valid_from, draft.valid_until)
        except InvalidLicenseError as exc:
            raise _invalid("valid_until", str(exc)) from None
        if draft.valid_until is not None and draft.valid_until <= now:
            raise _invalid("valid_until", "must be in the future")
        grant = Grant(
            id=uuid4(),
            tenant_id=draft.tenant_id,
            entitlement=draft.entitlement,
            plan_id=draft.plan_id,
            status="active",
            valid_from=draft.valid_from,
            valid_until=draft.valid_until,
            limits=draft.limits,
            reason=draft.reason,
            created_at=now,
            updated_at=now,
            created_by=actor,
            updated_by=actor,
        )
        async with self._store.transaction() as tx:
            await self._check_plan(tx, grant.plan_id, grant.entitlement)
            if not await tx.insert_grant(grant):
                raise ApiError(
                    409,
                    "conflict",
                    "This tenant already has a grant for this module; change or reactivate it.",
                )
            await self._record(tx, actor, "granted", grant, None, now)
        return grant

    async def grant_missing(
        self, actor: str, tenant_ids: Sequence[UUID], reason: str
    ) -> list[Grant]:
        """Grant every licensable module each tenant has no grant for yet. Existing grants,
        including suspended and revoked ones, stay as they are."""
        now = self._clock()
        created: list[Grant] = []
        async with self._store.transaction() as tx:
            for tenant_id in tenant_ids:
                for entitlement in self._catalog.entitlements:
                    grant = Grant(
                        id=uuid4(),
                        tenant_id=tenant_id,
                        entitlement=entitlement,
                        plan_id=None,
                        status="active",
                        valid_from=None,
                        valid_until=None,
                        limits={},
                        reason=reason,
                        created_at=now,
                        updated_at=now,
                        created_by=actor,
                        updated_by=actor,
                    )
                    if await tx.insert_grant(grant):
                        await self._record(tx, actor, "granted", grant, None, now)
                        created.append(grant)
        return created

    async def update_grant(self, actor: str, grant_id: UUID, changes: GrantChanges) -> Grant:
        now = self._clock()
        async with self._store.transaction() as tx:
            grant = await tx.grant(grant_id, for_update=True)
            if grant is None:
                raise ApiError(404, *_GRANT_NOT_FOUND)
            current = grant.effective_status(now)
            if current not in ("active", "none"):
                raise ApiError(409, "conflict", f"The grant is {current}; reactivate it first.")
            updated = replace(
                grant,
                plan_id=changes.plan_id if "plan_id" in changes.provided else grant.plan_id,
                valid_from=(
                    changes.valid_from if "valid_from" in changes.provided else grant.valid_from
                ),
                valid_until=(
                    changes.valid_until if "valid_until" in changes.provided else grant.valid_until
                ),
                limits=(
                    changes.limits
                    if "limits" in changes.provided and changes.limits is not None
                    else grant.limits
                ),
                reason=changes.reason if "reason" in changes.provided else grant.reason,
                updated_at=now,
                updated_by=actor,
            )
            try:
                check_window(updated.valid_from, updated.valid_until)
            except InvalidLicenseError as exc:
                raise _invalid("valid_until", str(exc)) from None
            if "plan_id" in changes.provided:
                await self._check_plan(tx, updated.plan_id, updated.entitlement)
            action: AuditAction = "updated"
            if updated.effective_status(now) == "expired":
                updated = replace(updated, status="expired")
                action = "expired"
            await tx.save_grant(updated)
            await self._record(tx, actor, action, updated, current, now)
        return updated

    async def change_status(
        self,
        actor: str,
        grant_id: UUID,
        action: StatusAction,
        reason: str | None,
        valid_until: datetime | None = None,
    ) -> Grant:
        now = self._clock()
        async with self._store.transaction() as tx:
            grant = await tx.grant(grant_id, for_update=True)
            if grant is None:
                raise ApiError(404, *_GRANT_NOT_FOUND)
            current = grant.effective_status(now)
            try:
                target = transition(grant, action, now, valid_until)
            except InvalidTransitionError as exc:
                raise ApiError(409, "conflict", f"The grant is {current}; cannot {action}.") from (
                    exc
                )
            except InvalidLicenseError as exc:
                raise _invalid("valid_until", str(exc)) from None
            updated = replace(
                grant,
                status=target,
                valid_until=(
                    valid_until
                    if action == "reactivate" and valid_until is not None
                    else grant.valid_until
                ),
                reason=reason,
                updated_at=now,
                updated_by=actor,
            )
            await tx.save_grant(updated)
            await self._record(tx, actor, _PAST_TENSE[action], updated, current, now)
        return updated

    async def expire_due(self, batch: int = 100) -> int:
        """Persist time-based expiry once, with audit and a license.changed event."""
        now = self._clock()
        async with self._store.transaction() as tx:
            due = await tx.due_for_expiry(now, batch)
            for grant in due:
                expired = replace(grant, status="expired", updated_at=now, updated_by=SYSTEM_ACTOR)
                await tx.save_grant(expired)
                await self._record(tx, SYSTEM_ACTOR, "expired", expired, "active", now)
        return len(due)

    async def _record(
        self,
        tx: LicensingTx,
        actor: str,
        action: AuditAction,
        grant: Grant,
        from_status: str | None,
        now: datetime,
    ) -> None:
        status = _event_status(grant, now)
        await tx.add_audit(
            AuditEntry(
                id=uuid4(),
                occurred_at=now,
                actor=actor,
                action=action,
                tenant_id=grant.tenant_id,
                grant_id=grant.id,
                plan_id=grant.plan_id,
                entitlement=grant.entitlement,
                from_status=from_status,
                to_status=grant.effective_status(now),
                reason=grant.reason if action != "expired" else None,
                details={
                    "valid_from": _iso(grant.valid_from),
                    "valid_until": _iso(grant.valid_until),
                    "limits": render_limits(grant.limits),
                },
            )
        )
        await tx.enqueue(license_changed(grant, status, actor, now))

    async def grant(self, grant_id: UUID) -> Grant:
        async with self._store.transaction() as tx:
            grant = await tx.grant(grant_id)
        if grant is None:
            raise ApiError(404, *_GRANT_NOT_FOUND)
        return grant

    async def grants(self, tenant_id: UUID | None, cursor: str | None, limit: int) -> Page[Grant]:
        scope = f"grants:{tenant_id or '*'}"
        after = None
        if cursor:
            try:
                created_at, grant_id = self._cursors.decode(scope, cursor)
                after = (datetime.fromisoformat(created_at), UUID(grant_id))
            except ValueError:
                raise ApiError(400, "bad_request", "The cursor is invalid.") from None
        async with self._store.transaction() as tx:
            rows = await tx.grants(tenant_id, after, limit + 1)
        items = rows[:limit]
        next_cursor = None
        if len(rows) > limit:
            last = items[-1]
            next_cursor = self._cursors.encode(scope, [last.created_at.isoformat(), str(last.id)])
        return Page(items, next_cursor)

    async def audit(
        self, tenant_id: UUID | None, grant_id: UUID | None, cursor: str | None, limit: int
    ) -> Page[AuditEntry]:
        scope = f"audit:{tenant_id or '*'}:{grant_id or '*'}"
        before = None
        if cursor:
            try:
                (position,) = self._cursors.decode(scope, cursor)
                before = int(position)
            except ValueError:
                raise ApiError(400, "bad_request", "The cursor is invalid.") from None
        async with self._store.transaction() as tx:
            rows = await tx.audit(tenant_id, grant_id, before, limit + 1)
        items = rows[:limit]
        next_cursor = None
        if len(rows) > limit:
            last = items[-1]
            next_cursor = self._cursors.encode(scope, [str(last.seq)])
        return Page(items, next_cursor)

    # Decisions -------------------------------------------------------------------------------

    def _view(
        self, entitlement: str, grant: Grant | None, plans: dict[str, Plan], now: datetime
    ) -> EntitlementView:
        name = self._catalog.name_of(entitlement)
        if grant is None:
            return EntitlementView(entitlement, name, "none", None, None, {}, None)
        plan = plans.get(grant.plan_id) if grant.plan_id else None
        return EntitlementView(
            entitlement=entitlement,
            name=name,
            status=grant.effective_status(now),
            valid_from=grant.valid_from,
            valid_until=grant.valid_until,
            limits=effective_limits(plan, grant),
            plan=plan,
        )

    async def decision(self, tenant_id: UUID, entitlement: str) -> EntitlementView:
        now = self._clock()
        async with self._store.transaction() as tx:
            grant = await tx.tenant_grant(tenant_id, entitlement)
            plans = await tx.plans_by_id([grant.plan_id] if grant and grant.plan_id else [])
        return self._view(entitlement, grant, plans, now)

    async def tenant_view(self, tenant_id: UUID) -> list[EntitlementView]:
        """Every licensable module for one tenant, including modules it has no grant for."""
        now = self._clock()
        async with self._store.transaction() as tx:
            granted = {grant.entitlement: grant for grant in await tx.tenant_grants(tenant_id)}
            plans = await tx.plans_by_id(g.plan_id for g in granted.values() if g.plan_id)
        entitlements = sorted(set(self._catalog.entitlements) | set(granted))
        return [self._view(name, granted.get(name), plans, now) for name in entitlements]
