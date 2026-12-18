"""Import worker: queues due polls, runs queued imports in order and relays the outbox."""

import asyncio
import logging
from typing import Protocol
from uuid import UUID

from agentos_service_kit import ApiError
from sqlalchemy import func, update
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_ingestion.adapters import queries
from agentos_ingestion.adapters.tables import import_runs
from agentos_ingestion.application.importer import Importer, RunReport

_log = logging.getLogger("agentos.ingestion.worker")
ENTITLEMENT = "ingestion"


class EntitlementGate(Protocol):
    async def require(self, tenant_id: UUID, entitlement: str) -> None: ...


class Worker:
    def __init__(
        self,
        engine: AsyncEngine,
        importer: Importer,
        entitlements: EntitlementGate,
        *,
        poll_seconds: float = 5.0,
        lease_seconds: int = 300,
    ) -> None:
        self._engine = engine
        self._importer = importer
        self._entitlements = entitlements
        self._poll = poll_seconds
        self._lease = lease_seconds

    async def run_once(self) -> UUID | None:
        """Process at most one import run. Returns its id, or None when nothing was queued."""
        async with self._engine.begin() as conn:
            await queries.queue_due_polls(conn)
        async with self._engine.begin() as conn:
            run = await queries.claim_next_run(conn, self._lease)
        if run is None:
            return None
        tenant_id: UUID = run.tenant_id
        run_id: UUID = run.id
        report = RunReport()
        try:
            await self._entitlements.require(tenant_id, ENTITLEMENT)
        except ApiError as exc:
            report.fatal = True
            report.error_code = "not_licensed" if exc.status == 403 else "licensing_unavailable"
        else:
            try:
                report = await self._importer.run(
                    tenant_id, run.source_id, run_id, run.mode, progress=self._heartbeat
                )
            except Exception as exc:
                _log.error(
                    "import failed",
                    extra={"fields": {"run_id": str(run_id), "error_type": type(exc).__name__}},
                )
                report.fatal, report.error_code = True, "internal_error"
        async with self._engine.begin() as conn:
            await queries.finish_run(
                conn,
                tenant_id,
                run_id,
                status=report.status,
                counts={
                    "accepted": report.counts.accepted,
                    "duplicate": report.counts.duplicate,
                    "skipped": report.counts.skipped,
                    "failed": report.counts.failed,
                },
                files={
                    "seen": report.files_seen,
                    "read": report.files_read,
                    "skipped": report.files_skipped,
                    "rotated": report.files_rotated,
                },
                usage_recorded=report.usage_recorded,
                error_code=report.error_code,
                error_files=report.error_files,
            )
        _log.info(
            "import finished",
            extra={
                "fields": {
                    "run_id": str(run_id),
                    "tenant_id": str(tenant_id),
                    "status": report.status,
                    "accepted": report.counts.accepted,
                    "duplicate": report.counts.duplicate,
                    "failed": report.counts.failed,
                    "usage_recorded": report.usage_recorded,
                }
            },
        )
        return run_id

    async def _heartbeat(self, tenant_id: UUID, run_id: UUID) -> None:
        async with self._engine.begin() as conn:
            await conn.execute(
                update(import_runs)
                .where(import_runs.c.tenant_id == tenant_id, import_runs.c.id == run_id)
                .values(heartbeat_at=func.now())
            )

    async def run(self, stop: asyncio.Event) -> None:
        while not stop.is_set():
            try:
                processed = await self.run_once()
            except Exception:
                _log.warning("worker iteration failed; retrying", exc_info=True)
                processed = None
            if processed is None:
                try:
                    await asyncio.wait_for(stop.wait(), timeout=self._poll)
                except TimeoutError:
                    pass
