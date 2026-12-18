"""Explicit, authorized backfill from the source services' usage exports.

An incremental backfill passes `since_boundary` from the highest boundary of a complete export
of a window that contains the requested one, so only usage recorded after it is read again.

Backfilled usage goes through the same `store_usage` as live events, so overlapping live
delivery, replays and repeated backfills converge on one cost line per usage key.
"""

import logging
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from pydantic import ValidationError
from sqlalchemy import Row, func, select, update
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from agentos_finops.adapters.exports import (
    SourceNotLicensedError,
    SourceUnavailableError,
    UsageExportSource,
)
from agentos_finops.adapters.licensing import LicenseGate, LicensingUnavailableError
from agentos_finops.adapters.tables import backfills, export_checkpoints, skipped_periods
from agentos_finops.application.budgets import evaluate_budgets
from agentos_finops.application.costlines import store_usage
from agentos_finops.domain.budgets import month_of
from agentos_finops.domain.usage import UsageFact, UsageRecordedV1

_log = logging.getLogger("agentos.finops.backfill")


@dataclass(slots=True)
class SourceResult:
    source: str
    status: str = "pending"
    pages: int = 0
    records: int = 0
    inserted: int = 0
    duplicates: int = 0
    rejected: int = 0
    outside_window: int = 0
    since_boundary: str | None = None
    boundary: str | None = None
    snapshot_at: str | None = None
    coverage_complete: bool | None = None
    coverage_reasons: list[str] = field(default_factory=list)
    error: str | None = None


class BackfillConflictError(Exception):
    pass


async def request_backfill(
    conn: AsyncConnection,
    *,
    tenant_id: UUID,
    actor: UUID,
    from_at: datetime,
    until_at: datetime,
    now: datetime,
    mode: str = "incremental",
) -> Row[Any]:
    """Queue a backfill. One queued or running backfill per tenant at a time."""
    active = (
        await conn.execute(
            select(backfills.c.id)
            .where(
                backfills.c.tenant_id == tenant_id, backfills.c.status.in_(("queued", "running"))
            )
            .with_for_update()
        )
    ).first()
    if active is not None:
        raise BackfillConflictError(str(active.id))
    return (
        await conn.execute(
            backfills.insert()
            .values(
                id=uuid4(),
                tenant_id=tenant_id,
                requested_by=actor,
                from_at=from_at,
                until_at=until_at,
                mode=mode,
                status="queued",
                created_at=now,
            )
            .returning(*backfills.c)
        )
    ).one()


async def get_backfill(
    conn: AsyncConnection, tenant_id: UUID, backfill_id: UUID
) -> Row[Any] | None:
    return (
        await conn.execute(
            select(backfills).where(
                backfills.c.tenant_id == tenant_id, backfills.c.id == backfill_id
            )
        )
    ).first()


async def list_backfills(conn: AsyncConnection, tenant_id: UUID, limit: int) -> Sequence[Row[Any]]:
    return (
        await conn.execute(
            select(backfills)
            .where(backfills.c.tenant_id == tenant_id)
            .order_by(backfills.c.created_at.desc())
            .limit(limit)
        )
    ).all()


class BackfillRunner:
    def __init__(
        self,
        engine: AsyncEngine,
        gate: LicenseGate,
        sources: Sequence[UsageExportSource],
        clock: Callable[[], datetime] = lambda: datetime.now(UTC),
    ) -> None:
        self._engine = engine
        self._gate = gate
        self._sources = sources
        self._clock = clock

    async def claim_next(self) -> UUID | None:
        async with self._engine.begin() as conn:
            row = (
                await conn.execute(
                    select(backfills.c.id)
                    .where(backfills.c.status == "queued")
                    .order_by(backfills.c.created_at)
                    .limit(1)
                    .with_for_update(skip_locked=True)
                )
            ).first()
            if row is None:
                return None
            await conn.execute(
                update(backfills)
                .where(backfills.c.id == row.id)
                .values(status="running", started_at=self._clock())
            )
            return UUID(str(row.id))

    async def _licensed(self, tenant_id: UUID) -> str | None:
        """None when active, otherwise the error code that stops the backfill."""
        try:
            status = await self._gate.status(tenant_id)
        except LicensingUnavailableError:
            return "dependency_unavailable"
        return None if status == "active" else "module_not_licensed"

    async def _finish(
        self,
        backfill_id: UUID,
        status: str,
        results: list[SourceResult],
        error_code: str | None = None,
    ) -> str:
        async with self._engine.begin() as conn:
            await conn.execute(
                update(backfills)
                .where(backfills.c.id == backfill_id)
                .values(
                    status=status,
                    sources=[asdict(result) for result in results],
                    inserted=sum(result.inserted for result in results),
                    duplicates=sum(result.duplicates for result in results),
                    rejected=sum(result.rejected for result in results),
                    error_code=error_code,
                    finished_at=self._clock(),
                )
            )
        _log.info(
            "backfill finished",
            extra={"fields": {"backfill_id": str(backfill_id), "status": status}},
        )
        return status

    async def run(self, backfill_id: UUID) -> str:
        async with self._engine.connect() as conn:
            job = (await conn.execute(select(backfills).where(backfills.c.id == backfill_id))).one()
        tenant_id: UUID = job.tenant_id
        from_at: datetime = job.from_at
        until_at: datetime = job.until_at
        if job.status != "running":
            return str(job.status)
        if error := await self._licensed(tenant_id):
            status = "cancelled" if error == "module_not_licensed" else "failed"
            return await self._finish(backfill_id, status, [], error)
        results: list[SourceResult] = []
        months: set[str] = set()
        stopped: str | None = None
        for source in self._sources:
            result = SourceResult(source=source.name)
            results.append(result)
            if stopped:
                result.status = "cancelled"
                continue
            if job.mode == "incremental":
                result.since_boundary = await self._checkpoint(
                    tenant_id, source.name, from_at, until_at
                )
            try:
                async for page in source.pages(tenant_id, from_at, until_at, result.since_boundary):
                    if stopped := await self._licensed(tenant_id):
                        result.status = "cancelled"
                        break
                    result.pages += 1
                    if result.pages == 1:
                        result.boundary = page.boundary
                        result.snapshot_at = page.as_of.isoformat()
                        result.coverage_complete = True
                    if not page.coverage_complete:
                        result.coverage_complete = False
                    result.coverage_reasons = sorted(
                        {*result.coverage_reasons, *page.coverage_reasons}
                    )
                    await self._store_page(
                        tenant_id, source.name, from_at, until_at, page.items, result, months
                    )
                else:
                    if result.coverage_complete:
                        result.status = "completed"
                        await self._save_checkpoint(
                            backfill_id, tenant_id, from_at, until_at, result
                        )
                    else:
                        result.status = "incomplete"
            except SourceNotLicensedError:
                result.status = "not_licensed"
                result.error = "module_not_licensed"
                result.coverage_reasons = [f"source_not_licensed:{source.name}"]
            except SourceUnavailableError as exc:
                result.status = "unavailable"
                result.error = str(exc)
        now = self._clock()
        async with self._engine.begin() as conn:
            for month in sorted(months):
                await evaluate_budgets(conn, tenant_id, month, now)
        if stopped:
            status = "cancelled" if stopped == "module_not_licensed" else "failed"
            return await self._finish(backfill_id, status, results, stopped)
        # A source the tenant is not licensed for has nothing this tenant may read: it does not
        # keep the job from completing. Outages (5xx, timeouts, other 403s) do.
        readable = [result for result in results if result.status != "not_licensed"]
        if all(result.status == "completed" for result in readable):
            async with self._engine.begin() as conn:
                await conn.execute(
                    update(skipped_periods)
                    .where(
                        skipped_periods.c.tenant_id == tenant_id,
                        skipped_periods.c.recovered_by.is_(None),
                        skipped_periods.c.first_occurred_at >= from_at,
                        skipped_periods.c.last_occurred_at < until_at,
                    )
                    .values(recovered_by=backfill_id, recovered_at=now)
                )
            return await self._finish(backfill_id, "completed", results)
        if any(result.status in ("completed", "incomplete") for result in readable):
            return await self._finish(backfill_id, "partial", results, "incomplete_coverage")
        return await self._finish(backfill_id, "failed", results, "sources_unavailable")

    async def _checkpoint(
        self, tenant_id: UUID, source: str, from_at: datetime, until_at: datetime
    ) -> str | None:
        """Highest boundary of a complete export of a window that contains this one."""
        async with self._engine.connect() as conn:
            return (
                await conn.execute(
                    select(export_checkpoints.c.boundary)
                    .where(
                        export_checkpoints.c.tenant_id == tenant_id,
                        export_checkpoints.c.source == source,
                        export_checkpoints.c.from_at <= from_at,
                        export_checkpoints.c.until_at >= until_at,
                    )
                    .order_by(
                        func.length(export_checkpoints.c.boundary).desc(),
                        export_checkpoints.c.boundary.desc(),
                    )
                    .limit(1)
                )
            ).scalar_one_or_none()

    async def _save_checkpoint(
        self,
        backfill_id: UUID,
        tenant_id: UUID,
        from_at: datetime,
        until_at: datetime,
        result: SourceResult,
    ) -> None:
        if result.boundary is None or result.snapshot_at is None:
            return
        async with self._engine.begin() as conn:
            await conn.execute(
                export_checkpoints.insert().values(
                    tenant_id=tenant_id,
                    source=result.source,
                    backfill_id=backfill_id,
                    from_at=from_at,
                    until_at=until_at,
                    boundary=result.boundary,
                    as_of=datetime.fromisoformat(result.snapshot_at),
                    created_at=self._clock(),
                )
            )

    async def _store_page(
        self,
        tenant_id: UUID,
        producer: str,
        from_at: datetime,
        until_at: datetime,
        items: list[dict[str, Any]],
        result: SourceResult,
        months: set[str],
    ) -> None:
        now = self._clock()
        async with self._engine.begin() as conn:
            for item in items:
                result.records += 1
                try:
                    payload = UsageRecordedV1.model_validate(item)
                except ValidationError:
                    result.rejected += 1
                    continue
                if not from_at <= payload.occurred_at < until_at:
                    result.outside_window += 1
                    continue
                fact = UsageFact.from_payload(tenant_id, producer, payload)
                if await store_usage(conn, fact, "backfill", now):
                    result.inserted += 1
                    months.add(month_of(fact.occurred_at))
                else:
                    result.duplicates += 1

    async def run_pending(self) -> int:
        processed = 0
        while (backfill_id := await self.claim_next()) is not None:
            await self.run(backfill_id)
            processed += 1
        return processed
