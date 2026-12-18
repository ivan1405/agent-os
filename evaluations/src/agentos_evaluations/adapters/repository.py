"""SQLAlchemy Core queries. Every query filters by tenant_id."""

from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Row, Select, func, insert, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from agentos_evaluations.adapters.tables import (
    agent_versions,
    case_results,
    cases,
    datasets,
    runs,
)
from agentos_evaluations.domain.model import (
    Case,
    CaseResult,
    CaseStatus,
    Dataset,
    Issue,
    Outcome,
    Run,
    RunMode,
    Summary,
)

Keyset = tuple[datetime, UUID]


def _page[T: Any](
    query: Select[T],
    columns: tuple[Any, Any],
    after: Keyset | None,
    *,
    newest_first: bool,
    limit: int,
) -> Select[T]:
    if after is not None:
        key = tuple_(*columns)
        query = query.where(key < tuple_(*after) if newest_first else key > tuple_(*after))
    order = [column.desc() for column in columns] if newest_first else list(columns)
    return query.order_by(*order).limit(limit + 1)


_case_count = (
    select(func.count())
    .where(cases.c.dataset_id == datasets.c.id, cases.c.tenant_id == datasets.c.tenant_id)
    .where(cases.c.archived.is_(False))
    .correlate(datasets)
    .scalar_subquery()
    .label("case_count")
)


def _dataset(row: Row[Any]) -> Dataset:
    return Dataset(
        id=row.id,
        tenant_id=row.tenant_id,
        agent_id=row.agent_id,
        name=row.name,
        description=row.description,
        revision=row.revision,
        case_count=row.case_count,
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _case(row: Row[Any]) -> Case:
    return Case(
        id=row.id,
        tenant_id=row.tenant_id,
        dataset_id=row.dataset_id,
        name=row.name,
        input=row.input,
        check_kind=row.check_kind,
        check_version=row.check_version,
        check=row.check,
        archived=row.archived,
        created_at=row.created_at,
    )


def _run(row: Row[Any], results: Sequence[CaseResult] = ()) -> Run:
    return Run(
        id=row.id,
        tenant_id=row.tenant_id,
        dataset_id=row.dataset_id,
        dataset_revision=row.dataset_revision,
        agent_id=row.agent_id,
        agent_version=row.agent_version,
        agent_digest=row.agent_digest,
        mode=RunMode(row.mode),
        summary=Summary(
            total=row.total,
            passed=row.passed,
            failed=row.failed,
            errored=row.errored,
            pass_rate=row.pass_rate,
            outcome=Outcome(row.outcome),
        ),
        created_by=row.created_by,
        created_at=row.created_at,
        completed_at=row.completed_at,
        results=tuple(results),
    )


async def list_datasets(
    conn: AsyncConnection, tenant_id: UUID, agent_id: UUID | None, after: Keyset | None, limit: int
) -> list[Dataset]:
    query = select(datasets, _case_count).where(datasets.c.tenant_id == tenant_id)
    if agent_id is not None:
        query = query.where(datasets.c.agent_id == agent_id)
    query = _page(
        query, (datasets.c.created_at, datasets.c.id), after, newest_first=False, limit=limit
    )
    return [_dataset(row) for row in await conn.execute(query)]


async def get_dataset(
    conn: AsyncConnection, tenant_id: UUID, dataset_id: UUID, *, for_update: bool = False
) -> Dataset | None:
    if for_update:
        await conn.execute(
            select(datasets.c.id)
            .where(datasets.c.tenant_id == tenant_id, datasets.c.id == dataset_id)
            .with_for_update()
        )
    query = select(datasets, _case_count).where(
        datasets.c.tenant_id == tenant_id, datasets.c.id == dataset_id
    )
    row = (await conn.execute(query)).first()
    return _dataset(row) if row else None


async def insert_dataset(conn: AsyncConnection, values: Mapping[str, Any]) -> None:
    await conn.execute(insert(datasets).values(**values))


async def update_dataset(
    conn: AsyncConnection, tenant_id: UUID, dataset_id: UUID, values: Mapping[str, Any]
) -> None:
    await conn.execute(
        update(datasets)
        .where(datasets.c.tenant_id == tenant_id, datasets.c.id == dataset_id)
        .values(**values)
    )


async def bump_revision(
    conn: AsyncConnection, tenant_id: UUID, dataset_id: UUID, now: datetime
) -> None:
    await update_dataset(
        conn, tenant_id, dataset_id, {"revision": datasets.c.revision + 1, "updated_at": now}
    )


async def list_cases(
    conn: AsyncConnection, tenant_id: UUID, dataset_id: UUID, *, include_archived: bool
) -> list[Case]:
    query = select(cases).where(cases.c.tenant_id == tenant_id, cases.c.dataset_id == dataset_id)
    if not include_archived:
        query = query.where(cases.c.archived.is_(False))
    query = query.order_by(cases.c.created_at, cases.c.id)
    return [_case(row) for row in await conn.execute(query)]


async def get_case(
    conn: AsyncConnection, tenant_id: UUID, dataset_id: UUID, case_id: UUID
) -> Case | None:
    query = select(cases).where(
        cases.c.tenant_id == tenant_id, cases.c.dataset_id == dataset_id, cases.c.id == case_id
    )
    row = (await conn.execute(query)).first()
    return _case(row) if row else None


async def insert_case(conn: AsyncConnection, values: Mapping[str, Any]) -> None:
    await conn.execute(insert(cases).values(**values))


async def archive_case(conn: AsyncConnection, tenant_id: UUID, case_id: UUID) -> None:
    await conn.execute(
        update(cases)
        .where(cases.c.tenant_id == tenant_id, cases.c.id == case_id)
        .values(archived=True)
    )


async def insert_run(
    conn: AsyncConnection, values: Mapping[str, Any], results: Sequence[Mapping[str, Any]]
) -> None:
    await conn.execute(insert(runs).values(**values))
    if results:
        await conn.execute(insert(case_results), [dict(r) for r in results])


async def _results(conn: AsyncConnection, tenant_id: UUID, run_id: UUID) -> list[CaseResult]:
    query = (
        select(case_results)
        .where(case_results.c.tenant_id == tenant_id, case_results.c.run_id == run_id)
        .order_by(case_results.c.position)
    )
    return [
        CaseResult(
            case_id=row.case_id,
            case_name=row.case_name,
            status=CaseStatus(row.status),
            check_kind=row.check_kind,
            check_version=row.check_version,
            issues=tuple(Issue(i["field"], i["issue"]) for i in row.issues),
            output_digest=row.output_digest,
        )
        for row in await conn.execute(query)
    ]


async def get_run(conn: AsyncConnection, tenant_id: UUID, run_id: UUID) -> Run | None:
    query = select(runs).where(runs.c.tenant_id == tenant_id, runs.c.id == run_id)
    row = (await conn.execute(query)).first()
    return _run(row, await _results(conn, tenant_id, run_id)) if row else None


async def run_by_idempotency_key(
    conn: AsyncConnection, tenant_id: UUID, key: str
) -> tuple[UUID, str | None] | None:
    query = select(runs.c.id, runs.c.request_hash).where(
        runs.c.tenant_id == tenant_id, runs.c.idempotency_key == key
    )
    row = (await conn.execute(query)).first()
    return (row.id, row.request_hash) if row else None


async def list_runs(
    conn: AsyncConnection,
    tenant_id: UUID,
    filters: Mapping[str, Any],
    after: Keyset | None,
    limit: int,
) -> list[Run]:
    query = select(runs).where(runs.c.tenant_id == tenant_id)
    for name, value in filters.items():
        if value is not None:
            query = query.where(runs.c[name] == value)
    query = _page(query, (runs.c.created_at, runs.c.id), after, newest_first=True, limit=limit)
    return [_run(row) for row in await conn.execute(query)]


async def latest_run(
    conn: AsyncConnection, tenant_id: UUID, dataset_id: UUID, agent_version: int
) -> Run | None:
    query = (
        select(runs)
        .where(
            runs.c.tenant_id == tenant_id,
            runs.c.dataset_id == dataset_id,
            runs.c.agent_version == agent_version,
        )
        .order_by(runs.c.completed_at.desc(), runs.c.id.desc())
        .limit(1)
    )
    row = (await conn.execute(query)).first()
    return _run(row, await _results(conn, tenant_id, row.id)) if row else None


async def published_digest(
    conn: AsyncConnection, tenant_id: UUID, agent_id: UUID, version: int
) -> str | None:
    query = select(agent_versions.c.digest).where(
        agent_versions.c.tenant_id == tenant_id,
        agent_versions.c.agent_id == agent_id,
        agent_versions.c.version == version,
    )
    digest = await conn.scalar(query)
    return str(digest) if digest is not None else None


async def record_published_version(conn: AsyncConnection, values: Mapping[str, Any]) -> None:
    await conn.execute(pg_insert(agent_versions).values(**values).on_conflict_do_nothing())
