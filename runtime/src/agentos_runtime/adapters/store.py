"""PostgreSQL persistence for runs, steps, usage and the outbox. Every query is tenant-scoped
or keyed by a run id that was first resolved within a tenant."""

from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID, uuid4

from agentos_messaging.outbox import enqueue
from sqlalchemy import Row, and_, func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from agentos_runtime.adapters import events
from agentos_runtime.adapters.tables import (
    outbox,
    run_steps,
    runs,
    usage_records,
    usage_sequences,
)
from agentos_runtime.domain.pricing import Pricing, Tokens
from agentos_runtime.domain.runs import ErrorCode, RunError, RunStatus

LEASE_MARGIN = timedelta(seconds=30)
ACTIVE = (RunStatus.QUEUED.value, RunStatus.RUNNING.value)


class DuplicateIdempotencyKey(Exception):
    pass


class LeaseLost(Exception):
    """Another worker owns the run now (this worker exceeded deadline + margin)."""


@dataclass(frozen=True, slots=True)
class NewRun:
    id: str
    tenant_id: UUID
    agent_id: UUID
    agent_version: int
    digest: str
    definition: dict[str, Any]
    mode: str
    created_by: str
    actor_role: str
    caller: str
    idempotency_key: str | None
    request_hash: str
    input: dict[str, Any]
    provider: str
    model: str
    simulated: bool
    rate_version: str | None
    deadline_at: datetime
    correlation_id: str | None
    created_at: datetime


@dataclass(frozen=True, slots=True)
class Finish:
    status: RunStatus
    output: dict[str, Any] | None = None
    error: RunError | None = None


@dataclass(frozen=True, slots=True)
class UsageFact:
    usage_id: str
    provider: str
    model: str
    simulated: bool
    tokens: Tokens
    pricing: Pricing


class RunStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def find_by_key(self, tenant_id: UUID, caller: str, key: str) -> Row[Any] | None:
        async with self.engine.connect() as conn:
            return (
                await conn.execute(
                    select(runs).where(
                        runs.c.tenant_id == tenant_id,
                        runs.c.caller == caller,
                        runs.c.idempotency_key == key,
                    )
                )
            ).first()

    async def insert(self, run: NewRun) -> Row[Any]:
        values = {field: getattr(run, field) for field in NewRun.__dataclass_fields__}
        values |= {"status": RunStatus.QUEUED.value, "updated_at": run.created_at}
        try:
            async with self.engine.begin() as conn:
                return (await conn.execute(runs.insert().values(**values).returning(runs))).one()
        except IntegrityError as exc:
            if "uq_runs_idempotency" in str(exc.orig):
                raise DuplicateIdempotencyKey() from exc
            raise

    async def get(self, tenant_id: UUID, run_id: str) -> Row[Any] | None:
        async with self.engine.connect() as conn:
            return (
                await conn.execute(
                    select(runs).where(runs.c.tenant_id == tenant_id, runs.c.id == run_id)
                )
            ).first()

    async def details(self, run_id: str) -> tuple[list[Row[Any]], list[Row[Any]]]:
        async with self.engine.connect() as conn:
            steps = (
                await conn.execute(
                    select(run_steps).where(run_steps.c.run_id == run_id).order_by(run_steps.c.seq)
                )
            ).all()
            usage = (
                await conn.execute(
                    select(usage_records)
                    .where(usage_records.c.run_id == run_id)
                    .order_by(usage_records.c.seq)
                )
            ).all()
        return list(steps), list(usage)

    async def list_runs(
        self,
        tenant_id: UUID,
        *,
        created_by: str | None,
        agent_id: UUID | None,
        agent_version: int | None,
        status: str | None,
        before: tuple[datetime, str] | None,
        limit: int,
    ) -> list[Row[Any]]:
        query = select(runs).where(runs.c.tenant_id == tenant_id)
        if created_by is not None:
            query = query.where(runs.c.created_by == created_by)
        if agent_id is not None:
            query = query.where(runs.c.agent_id == agent_id)
        if agent_version is not None:
            query = query.where(runs.c.agent_version == agent_version)
        if status is not None:
            query = query.where(runs.c.status == status)
        if before is not None:
            created_at, run_id = before
            query = query.where(
                or_(
                    runs.c.created_at < created_at,
                    and_(runs.c.created_at == created_at, runs.c.id < run_id),
                )
            )
        query = query.order_by(runs.c.created_at.desc(), runs.c.id.desc()).limit(limit)
        async with self.engine.connect() as conn:
            return list((await conn.execute(query)).all())

    async def status(self, tenant_id: UUID, run_id: str) -> Any:
        async with self.engine.connect() as conn:
            return (
                await conn.execute(
                    select(runs.c.id, runs.c.status, runs.c.updated_at, runs.c.error_code).where(
                        runs.c.tenant_id == tenant_id, runs.c.id == run_id
                    )
                )
            ).first()

    async def request_cancel(self, tenant_id: UUID, run_id: str, now: datetime) -> Row[Any] | None:
        async with self.engine.begin() as conn:
            row = (
                await conn.execute(
                    select(runs)
                    .where(runs.c.tenant_id == tenant_id, runs.c.id == run_id)
                    .with_for_update()
                )
            ).first()
            if row is None or row.status not in ACTIVE:
                return row
            if row.status == RunStatus.QUEUED.value:
                return await self._finish(
                    conn,
                    row.id,
                    None,
                    Finish(RunStatus.CANCELLED, error=RunError(ErrorCode.CANCELLED)),
                    now,
                )
            return (
                await conn.execute(
                    update(runs)
                    .where(runs.c.id == run_id)
                    .values(cancel_requested_at=func.coalesce(runs.c.cancel_requested_at, now))
                    .returning(runs)
                )
            ).one()

    async def cancel_requested(self, run_id: str) -> bool:
        async with self.engine.connect() as conn:
            value = (
                await conn.execute(select(runs.c.cancel_requested_at).where(runs.c.id == run_id))
            ).scalar()
        return value is not None

    async def claim(self, worker_id: str, now: datetime) -> Row[Any] | None:
        candidate = (
            select(runs.c.id)
            .where(
                or_(
                    runs.c.status == RunStatus.QUEUED.value,
                    and_(
                        runs.c.status == RunStatus.RUNNING.value,
                        runs.c.lease_expires_at < now,
                    ),
                )
            )
            .order_by(runs.c.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
            .scalar_subquery()
        )
        async with self.engine.begin() as conn:
            return (
                await conn.execute(
                    update(runs)
                    .where(runs.c.id == candidate)
                    .values(
                        status=RunStatus.RUNNING.value,
                        started_at=func.coalesce(runs.c.started_at, now),
                        lease_owner=worker_id,
                        lease_expires_at=runs.c.deadline_at + LEASE_MARGIN,
                        updated_at=now,
                    )
                    .returning(runs)
                )
            ).first()

    async def dispatch_model_step(
        self, run: Row[Any], worker_id: str, seq: int, now: datetime
    ) -> None:
        """Commit the intent to call the provider before calling it, so a crash leaves a
        `dispatched` step that is resolved as `unknown`, never re-sent."""
        async with self.engine.begin() as conn:
            await self._touch(conn, run.id, worker_id, now)
            await conn.execute(
                run_steps.insert().values(
                    run_id=run.id,
                    seq=seq,
                    tenant_id=run.tenant_id,
                    kind="model",
                    status="dispatched",
                    provider=run.provider,
                    model=run.model,
                    started_at=now,
                )
            )

    async def resolve_step(
        self, run_id: str, seq: int, status: str, error_code: str | None, now: datetime
    ) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                update(run_steps)
                .where(run_steps.c.run_id == run_id, run_steps.c.seq == seq)
                .values(status=status, error_code=error_code, finished_at=now)
            )

    async def record_model_result(
        self,
        run: Row[Any],
        worker_id: str,
        seq: int,
        usage: UsageFact,
        *,
        latency_ms: int,
        transcript: list[dict[str, Any]],
        now: datetime,
        finish: Finish | None,
    ) -> None:
        """Usage is a fact even if the lease was lost: it is recorded (once) before the
        lease-guarded run update, all in one transaction with its event."""
        async with self.engine.begin() as conn:
            await conn.execute(
                update(run_steps)
                .where(run_steps.c.run_id == run.id, run_steps.c.seq == seq)
                .values(
                    status="completed",
                    usage_id=usage.usage_id,
                    latency_ms=latency_ms,
                    finished_at=now,
                )
            )
            await self._record_usage(conn, run, usage, now)
            await self._touch(conn, run.id, worker_id, now, transcript=transcript)
            if finish is not None:
                await self._finish(conn, run.id, worker_id, finish, now)

    async def record_tool_step(
        self,
        run: Row[Any],
        worker_id: str,
        seq: int,
        *,
        tool_id: str,
        status: str,
        error_code: str | None,
        latency_ms: int,
        started_at: datetime,
        transcript: list[dict[str, Any]],
        tool_call_count: int,
        now: datetime,
    ) -> None:
        async with self.engine.begin() as conn:
            await self._touch(
                conn, run.id, worker_id, now, transcript=transcript, tool_call_count=tool_call_count
            )
            await conn.execute(
                run_steps.insert().values(
                    run_id=run.id,
                    seq=seq,
                    tenant_id=run.tenant_id,
                    kind="tool",
                    status=status,
                    tool_id=tool_id,
                    error_code=error_code,
                    latency_ms=latency_ms,
                    started_at=started_at,
                    finished_at=now,
                )
            )

    async def finish(
        self, run_id: str, worker_id: str | None, finish: Finish, now: datetime
    ) -> Row[Any] | None:
        async with self.engine.begin() as conn:
            return await self._finish(conn, run_id, worker_id, finish, now)

    async def usage_boundary(self, tenant_id: UUID) -> tuple[int, datetime]:
        """The tenant's highest committed usage sequence and the time it was read."""
        last = (
            select(usage_sequences.c.last)
            .where(usage_sequences.c.tenant_id == tenant_id)
            .scalar_subquery()
        )
        async with self.engine.connect() as conn:
            row = (await conn.execute(select(func.coalesce(last, 0), func.now()))).one()
        return int(row[0]), row[1]

    async def usage_page(
        self,
        tenant_id: UUID,
        *,
        after: int,
        boundary: int,
        occurred_from: datetime | None,
        occurred_to: datetime | None,
        limit: int,
    ) -> list[Row[Any]]:
        query = select(usage_records).where(
            usage_records.c.tenant_id == tenant_id,
            usage_records.c.sequence > after,
            usage_records.c.sequence <= boundary,
        )
        if occurred_from is not None:
            query = query.where(usage_records.c.occurred_at >= occurred_from)
        if occurred_to is not None:
            query = query.where(usage_records.c.occurred_at < occurred_to)
        async with self.engine.connect() as conn:
            return list(
                (await conn.execute(query.order_by(usage_records.c.sequence).limit(limit))).all()
            )

    async def ping(self) -> None:
        async with self.engine.connect() as conn:
            await conn.execute(select(1))

    async def _touch(
        self,
        conn: AsyncConnection,
        run_id: str,
        worker_id: str,
        now: datetime,
        **values: Any,
    ) -> None:
        result = await conn.execute(
            update(runs)
            .where(
                runs.c.id == run_id,
                runs.c.lease_owner == worker_id,
                runs.c.status == RunStatus.RUNNING.value,
            )
            .values(updated_at=now, **values)
            .returning(runs.c.id)
        )
        if result.first() is None:
            raise LeaseLost()

    async def _record_usage(
        self, conn: AsyncConnection, run: Row[Any], usage: UsageFact, now: datetime
    ) -> None:
        cost: Decimal | None = usage.pricing.estimated_cost
        sequence = (
            await conn.execute(
                pg_insert(usage_sequences)
                .values(tenant_id=run.tenant_id, last=1)
                .on_conflict_do_update(
                    index_elements=[usage_sequences.c.tenant_id],
                    set_={"last": usage_sequences.c.last + 1},
                )
                .returning(usage_sequences.c.last)
            )
        ).scalar_one()
        row = (
            await conn.execute(
                pg_insert(usage_records)
                .values(
                    tenant_id=run.tenant_id,
                    sequence=sequence,
                    usage_id=usage.usage_id,
                    event_id=uuid4(),
                    run_id=run.id,
                    agent_id=run.agent_id,
                    agent_version=run.agent_version,
                    provider=usage.provider,
                    model=usage.model,
                    simulated=usage.simulated,
                    occurred_at=now,
                    recorded_at=now,
                    input_uncached=usage.tokens.input_uncached,
                    cache_read=usage.tokens.cache_read,
                    cache_write=usage.tokens.cache_write,
                    output=usage.tokens.output,
                    reasoning=usage.tokens.reasoning,
                    pricing_status=usage.pricing.status,
                    currency=usage.pricing.currency,
                    rate_version=usage.pricing.rate_version,
                    estimated_cost=cost,
                )
                .on_conflict_do_nothing(constraint="uq_usage_records_usage_id")
                .returning(usage_records)
            )
        ).first()
        if row is not None:
            await enqueue(
                conn,
                outbox,
                events.usage_recorded(
                    row, run.correlation_id, events.run_initiator(run.created_by)
                ),
            )

    async def _finish(
        self,
        conn: AsyncConnection,
        run_id: str,
        worker_id: str | None,
        finish: Finish,
        now: datetime,
    ) -> Row[Any] | None:
        query = update(runs).where(runs.c.id == run_id, runs.c.status.in_(ACTIVE))
        if worker_id is not None:
            query = query.where(runs.c.lease_owner == worker_id)
        row = (
            await conn.execute(
                query.values(
                    status=finish.status.value,
                    output=finish.output,
                    error_code=finish.error.code.value if finish.error else None,
                    error_retryable=finish.error.retryable if finish.error else None,
                    finished_at=now,
                    updated_at=now,
                    lease_owner=None,
                    lease_expires_at=None,
                ).returning(runs)
            )
        ).first()
        if row is None:
            return None
        usage_ids = list(
            (
                await conn.execute(
                    select(usage_records.c.usage_id)
                    .where(usage_records.c.run_id == run_id)
                    .order_by(usage_records.c.seq)
                )
            ).scalars()
        )
        await enqueue(conn, outbox, events.run_completed(row, finished_at=now, usage_ids=usage_ids))
        return row
