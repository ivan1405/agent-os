from collections.abc import AsyncIterator, Iterable
from contextlib import asynccontextmanager
from datetime import datetime
from decimal import Decimal
from typing import Any, cast
from uuid import UUID

from agentos_messaging import EventEnvelope
from agentos_messaging.outbox import enqueue
from sqlalchemy import Select, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from agentos_licensing.adapters.tables import grants, license_audit, outbox, plans
from agentos_licensing.domain.models import (
    AuditAction,
    AuditEntry,
    Grant,
    GrantStatus,
    Limits,
    Plan,
    render_limits,
)


def _limits(raw: dict[str, str]) -> Limits:
    return {key: Decimal(value) for key, value in raw.items()}


def _plan(row: Any) -> Plan:
    return Plan(
        id=row.id,
        name=row.name,
        description=row.description,
        entitlements=tuple(row.entitlements),
        limits=_limits(row.limits),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _grant(row: Any) -> Grant:
    return Grant(
        id=row.id,
        tenant_id=row.tenant_id,
        entitlement=row.entitlement,
        plan_id=row.plan_id,
        status=cast(GrantStatus, row.status),
        valid_from=row.valid_from,
        valid_until=row.valid_until,
        limits=_limits(row.limits),
        reason=row.reason,
        created_at=row.created_at,
        updated_at=row.updated_at,
        created_by=row.created_by,
        updated_by=row.updated_by,
    )


def _grant_values(grant: Grant) -> dict[str, Any]:
    return {
        "plan_id": grant.plan_id,
        "status": grant.status,
        "valid_from": grant.valid_from,
        "valid_until": grant.valid_until,
        "limits": render_limits(grant.limits),
        "reason": grant.reason,
        "updated_at": grant.updated_at,
        "updated_by": grant.updated_by,
    }


class LicensingTx:
    def __init__(self, conn: AsyncConnection) -> None:
        self._conn = conn

    async def plans(self) -> list[Plan]:
        return [_plan(row) for row in await self._conn.execute(select(plans).order_by(plans.c.id))]

    async def plans_by_id(self, plan_ids: Iterable[str]) -> dict[str, Plan]:
        ids = sorted(set(plan_ids))
        if not ids:
            return {}
        rows = await self._conn.execute(select(plans).where(plans.c.id.in_(ids)))
        return {row.id: _plan(row) for row in rows}

    async def plan(self, plan_id: str, *, for_update: bool = False) -> Plan | None:
        query = select(plans).where(plans.c.id == plan_id)
        if for_update:
            query = query.with_for_update()
        row = (await self._conn.execute(query)).first()
        return _plan(row) if row else None

    async def insert_plan(self, plan: Plan) -> bool:
        result = await self._conn.execute(
            insert(plans)
            .values(
                id=plan.id,
                name=plan.name,
                description=plan.description,
                entitlements=list(plan.entitlements),
                limits=render_limits(plan.limits),
                created_at=plan.created_at,
                updated_at=plan.updated_at,
            )
            .on_conflict_do_nothing()
            .returning(plans.c.id)
        )
        return result.first() is not None

    async def save_plan(self, plan: Plan) -> None:
        await self._conn.execute(
            update(plans)
            .where(plans.c.id == plan.id)
            .values(
                name=plan.name,
                description=plan.description,
                entitlements=list(plan.entitlements),
                limits=render_limits(plan.limits),
                updated_at=plan.updated_at,
            )
        )

    async def grant(self, grant_id: UUID, *, for_update: bool = False) -> Grant | None:
        query = select(grants).where(grants.c.id == grant_id)
        if for_update:
            query = query.with_for_update()
        row = (await self._conn.execute(query)).first()
        return _grant(row) if row else None

    async def insert_grant(self, grant: Grant) -> bool:
        result = await self._conn.execute(
            insert(grants)
            .values(
                id=grant.id,
                tenant_id=grant.tenant_id,
                entitlement=grant.entitlement,
                created_at=grant.created_at,
                created_by=grant.created_by,
                **_grant_values(grant),
            )
            .on_conflict_do_nothing(index_elements=[grants.c.tenant_id, grants.c.entitlement])
            .returning(grants.c.id)
        )
        return result.first() is not None

    async def save_grant(self, grant: Grant) -> None:
        await self._conn.execute(
            update(grants).where(grants.c.id == grant.id).values(**_grant_values(grant))
        )

    async def grants(
        self, tenant_id: UUID | None, after: tuple[datetime, UUID] | None, limit: int
    ) -> list[Grant]:
        query: Select[Any] = select(grants).order_by(grants.c.created_at, grants.c.id).limit(limit)
        if tenant_id is not None:
            query = query.where(grants.c.tenant_id == tenant_id)
        if after is not None:
            query = query.where(tuple_(grants.c.created_at, grants.c.id) > tuple_(*after))
        return [_grant(row) for row in await self._conn.execute(query)]

    async def tenant_grants(self, tenant_id: UUID) -> list[Grant]:
        rows = await self._conn.execute(
            select(grants).where(grants.c.tenant_id == tenant_id).order_by(grants.c.entitlement)
        )
        return [_grant(row) for row in rows]

    async def tenant_grant(self, tenant_id: UUID, entitlement: str) -> Grant | None:
        row = (
            await self._conn.execute(
                select(grants).where(
                    grants.c.tenant_id == tenant_id, grants.c.entitlement == entitlement
                )
            )
        ).first()
        return _grant(row) if row else None

    async def due_for_expiry(self, now: datetime, limit: int) -> list[Grant]:
        rows = await self._conn.execute(
            select(grants)
            .where(grants.c.status == "active", grants.c.valid_until <= now)
            .order_by(grants.c.valid_until)
            .limit(limit)
            .with_for_update(skip_locked=True)
        )
        return [_grant(row) for row in rows]

    async def add_audit(self, entry: AuditEntry) -> None:
        await self._conn.execute(
            license_audit.insert().values(
                id=entry.id,
                occurred_at=entry.occurred_at,
                actor=entry.actor,
                action=entry.action,
                tenant_id=entry.tenant_id,
                grant_id=entry.grant_id,
                plan_id=entry.plan_id,
                entitlement=entry.entitlement,
                from_status=entry.from_status,
                to_status=entry.to_status,
                reason=entry.reason,
                details=entry.details,
            )
        )

    async def audit(
        self,
        tenant_id: UUID | None,
        grant_id: UUID | None,
        before: int | None,
        limit: int,
    ) -> list[AuditEntry]:
        query: Select[Any] = select(license_audit).order_by(license_audit.c.seq.desc()).limit(limit)
        if tenant_id is not None:
            query = query.where(license_audit.c.tenant_id == tenant_id)
        if grant_id is not None:
            query = query.where(license_audit.c.grant_id == grant_id)
        if before is not None:
            query = query.where(license_audit.c.seq < before)
        return [
            AuditEntry(
                id=row.id,
                occurred_at=row.occurred_at,
                actor=row.actor,
                action=cast(AuditAction, row.action),
                tenant_id=row.tenant_id,
                grant_id=row.grant_id,
                plan_id=row.plan_id,
                entitlement=row.entitlement,
                from_status=row.from_status,
                to_status=row.to_status,
                reason=row.reason,
                details=row.details,
                seq=row.seq,
            )
            for row in await self._conn.execute(query)
        ]

    async def enqueue(self, envelope: EventEnvelope) -> None:
        await enqueue(self._conn, outbox, envelope)


class LicensingStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[LicensingTx]:
        async with self.engine.begin() as conn:
            yield LicensingTx(conn)

    async def ping(self) -> None:
        async with self.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
