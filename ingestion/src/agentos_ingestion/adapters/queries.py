"""Read and management queries. Every statement filters on the caller's tenant."""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import ColumnElement, Row, and_, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from agentos_ingestion.adapters.store import iso
from agentos_ingestion.adapters.tables import (
    export_counters,
    import_runs,
    projects,
    quarantine,
    sessions,
    source_files,
    sources,
    usage_records,
)
from agentos_ingestion.config import RootConfig
from agentos_ingestion.domain import identity
from agentos_ingestion.domain.diagnostics import DETAILS, ERRORS
from agentos_ingestion.domain.tokens import CATEGORIES


class ConflictError(Exception):
    pass


def _iso(value: datetime | None) -> str | None:
    return iso(value) if value else None


def _parse(value: str) -> datetime:
    return datetime.fromisoformat(value)


def _error(code: str | None, files: int | None) -> dict[str, Any] | None:
    if not code:
        return None
    message, action = ERRORS.get(code, ERRORS["internal_error"])
    error: dict[str, Any] = {"code": code, "message": message, "action": action}
    if files:
        error["files"] = files
    return error


def run_view(row: Row[Any]) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "source_id": str(row.source_id),
        "mode": row.mode,
        "status": row.status,
        "requested_at": iso(row.requested_at),
        "started_at": _iso(row.started_at),
        "finished_at": _iso(row.finished_at),
        "counts": {
            "accepted": row.accepted,
            "duplicate": row.duplicate,
            "skipped": row.skipped,
            "failed": row.failed,
        },
        "files": {
            "seen": row.files_seen,
            "read": row.files_read,
            "skipped": row.files_skipped,
            "rotated": row.files_rotated,
        },
        "usage_recorded": row.usage_recorded,
        "error": _error(row.error_code, row.error_files),
    }


async def _status(conn: AsyncConnection, tenant_id: UUID, source: Row[Any]) -> dict[str, Any]:
    runs = import_runs.c
    totals = (
        await conn.execute(
            select(
                func.coalesce(func.sum(runs.accepted), 0).label("accepted"),
                func.coalesce(func.sum(runs.duplicate), 0).label("duplicate"),
                func.coalesce(func.sum(runs.skipped), 0).label("skipped"),
                func.coalesce(func.sum(runs.failed), 0).label("failed"),
                func.max(runs.finished_at)
                .filter(runs.status.in_(("succeeded", "partial")))
                .label("last_sync_at"),
                func.max(runs.started_at).label("last_attempt_at"),
            ).where(runs.tenant_id == tenant_id, runs.source_id == source.id)
        )
    ).one()
    active = (
        await conn.execute(
            select(import_runs)
            .where(runs.tenant_id == tenant_id, runs.source_id == source.id)
            .order_by(runs.requested_at.desc(), runs.id.desc())
            .limit(1)
        )
    ).first()
    last_finished = (
        await conn.execute(
            select(import_runs)
            .where(
                runs.tenant_id == tenant_id,
                runs.source_id == source.id,
                runs.status.in_(("succeeded", "partial", "failed")),
            )
            .order_by(runs.finished_at.desc(), runs.id.desc())
            .limit(1)
        )
    ).first()
    files = (
        await conn.execute(
            select(
                func.count().label("files"),
                func.coalesce(func.sum(source_files.c.pending_bytes), 0).label("pending"),
            ).where(source_files.c.tenant_id == tenant_id, source_files.c.source_id == source.id)
        )
    ).one()
    quarantined = (
        await conn.execute(
            select(func.count()).where(
                quarantine.c.tenant_id == tenant_id, quarantine.c.source_id == source.id
            )
        )
    ).scalar_one()
    if not source.enabled:
        state = "disabled"
    elif active is not None and active.status in ("queued", "running"):
        state = active.status
    elif last_finished is None:
        state = "never_synced"
    elif last_finished.status == "failed":
        state = "error"
    elif last_finished.status == "partial":
        state = "partial"
    else:
        state = "ok"
    next_poll = None
    if source.enabled and source.poll_interval_seconds and source.kind != "normalized_batch":
        base = totals.last_attempt_at or source.created_at
        next_poll = iso(base + timedelta(seconds=source.poll_interval_seconds))
    return {
        "state": state,
        "last_sync_at": _iso(totals.last_sync_at),
        "last_attempt_at": _iso(totals.last_attempt_at),
        "next_poll_at": next_poll,
        "totals": {
            "accepted": int(totals.accepted),
            "duplicate": int(totals.duplicate),
            "skipped": int(totals.skipped),
            "failed": int(totals.failed),
        },
        "last_run": run_view(last_finished) if last_finished is not None else None,
        "files_tracked": int(files.files),
        "pending_bytes": int(files.pending),
        "quarantined": int(quarantined),
        "error": _error(last_finished.error_code, last_finished.error_files)
        if last_finished is not None
        else None,
    }


async def source_view(conn: AsyncConnection, tenant_id: UUID, row: Row[Any]) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "name": row.name,
        "kind": row.kind,
        "root": row.root,
        "enabled": row.enabled,
        "poll_interval_seconds": row.poll_interval_seconds,
        "agent_id": str(row.agent_id) if row.agent_id else None,
        "status": await _status(conn, tenant_id, row),
        "created_at": iso(row.created_at),
        "updated_at": iso(row.updated_at),
    }


async def get_source_row(
    conn: AsyncConnection, tenant_id: UUID, source_id: UUID
) -> Row[Any] | None:
    return (
        await conn.execute(
            select(sources).where(sources.c.tenant_id == tenant_id, sources.c.id == source_id)
        )
    ).first()


async def create_source(
    conn: AsyncConnection,
    tenant_id: UUID,
    *,
    name: str,
    kind: str,
    root: str | None,
    simulated: bool,
    enabled: bool,
    poll_interval_seconds: int | None,
    created_by: str,
) -> Row[Any]:
    try:
        async with conn.begin_nested():
            result = await conn.execute(
                pg_insert(sources)
                .values(
                    id=uuid4(),
                    tenant_id=tenant_id,
                    name=name,
                    kind=kind,
                    root=root,
                    simulated=simulated,
                    enabled=enabled,
                    poll_interval_seconds=poll_interval_seconds,
                    created_by=created_by,
                )
                .returning(sources)
            )
    except IntegrityError as exc:
        raise ConflictError("name") from exc
    return result.one()


async def update_source(
    conn: AsyncConnection, tenant_id: UUID, source_id: UUID, changes: dict[str, Any]
) -> Row[Any] | None:
    try:
        async with conn.begin_nested():
            result = await conn.execute(
                update(sources)
                .where(sources.c.tenant_id == tenant_id, sources.c.id == source_id)
                .values(**changes, updated_at=func.now())
                .returning(sources)
            )
            return result.first()
    except IntegrityError as exc:
        raise ConflictError("name") from exc


async def list_sources(
    conn: AsyncConnection, tenant_id: UUID, after: dict[str, Any] | None, limit: int
) -> tuple[list[Row[Any]], dict[str, Any] | None]:
    query = select(sources).where(sources.c.tenant_id == tenant_id)
    if after:
        created, last_id = _parse(after["c"]), UUID(after["i"])
        query = query.where(
            or_(
                sources.c.created_at > created,
                and_(sources.c.created_at == created, sources.c.id > last_id),
            )
        )
    rows = list(
        (
            await conn.execute(query.order_by(sources.c.created_at, sources.c.id).limit(limit + 1))
        ).all()
    )
    more = len(rows) > limit
    rows = rows[:limit]
    position = {"c": rows[-1].created_at.isoformat(), "i": str(rows[-1].id)} if more else None
    return rows, position


async def create_run(
    conn: AsyncConnection,
    tenant_id: UUID,
    source_id: UUID,
    mode: str,
    *,
    requested_by: str | None,
    status: str = "queued",
) -> Row[Any]:
    try:
        async with conn.begin_nested():
            values: dict[str, Any] = {
                "id": uuid4(),
                "tenant_id": tenant_id,
                "source_id": source_id,
                "mode": mode,
                "status": status,
                "requested_by": requested_by,
            }
            if status == "running":
                values["started_at"] = func.now()
                values["heartbeat_at"] = func.now()
            result = await conn.execute(
                pg_insert(import_runs).values(**values).returning(import_runs)
            )
    except IntegrityError as exc:
        raise ConflictError("active import") from exc
    return result.one()


async def get_run(conn: AsyncConnection, tenant_id: UUID, run_id: UUID) -> Row[Any] | None:
    return (
        await conn.execute(
            select(import_runs).where(
                import_runs.c.tenant_id == tenant_id, import_runs.c.id == run_id
            )
        )
    ).first()


async def list_runs(
    conn: AsyncConnection,
    tenant_id: UUID,
    source_id: UUID,
    after: dict[str, Any] | None,
    limit: int,
) -> tuple[list[Row[Any]], dict[str, Any] | None]:
    runs = import_runs.c
    query = select(import_runs).where(runs.tenant_id == tenant_id, runs.source_id == source_id)
    if after:
        at, last_id = _parse(after["r"]), UUID(after["i"])
        query = query.where(
            or_(runs.requested_at < at, and_(runs.requested_at == at, runs.id < last_id))
        )
    rows = list(
        (
            await conn.execute(
                query.order_by(runs.requested_at.desc(), runs.id.desc()).limit(limit + 1)
            )
        ).all()
    )
    more = len(rows) > limit
    rows = rows[:limit]
    position = {"r": rows[-1].requested_at.isoformat(), "i": str(rows[-1].id)} if more else None
    return rows, position


async def finish_run(
    conn: AsyncConnection,
    tenant_id: UUID,
    run_id: UUID,
    *,
    status: str,
    counts: dict[str, int],
    files: dict[str, int],
    usage_recorded: int,
    error_code: str | None,
    error_files: int | None,
) -> None:
    await conn.execute(
        update(import_runs)
        .where(import_runs.c.tenant_id == tenant_id, import_runs.c.id == run_id)
        .values(
            status=status,
            finished_at=func.now(),
            heartbeat_at=func.now(),
            usage_recorded=usage_recorded,
            error_code=error_code,
            error_files=error_files or None,
            files_seen=files["seen"],
            files_read=files["read"],
            files_skipped=files["skipped"],
            files_rotated=files["rotated"],
            **counts,
        )
    )


async def claim_next_run(conn: AsyncConnection, lease_seconds: int) -> Row[Any] | None:
    """Claim the oldest queued run, or one whose worker stopped heartbeating."""
    runs = import_runs.c
    stale = text(f"heartbeat_at < now() - interval '{int(lease_seconds)} seconds'")
    row = (
        await conn.execute(
            select(import_runs)
            .where(
                or_(runs.status == "queued", and_(runs.status == "running", stale)),
                runs.mode != "batch",
            )
            .order_by(runs.requested_at, runs.id)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
    ).first()
    if row is None:
        return None
    return (
        await conn.execute(
            update(import_runs)
            .where(runs.id == row.id)
            .values(status="running", started_at=func.now(), heartbeat_at=func.now())
            .returning(import_runs)
        )
    ).one()


ROOT_SOURCE_CREATOR = "system:ingestion"


async def ensure_root_sources(
    conn: AsyncConnection, roots: Sequence[RootConfig], poll_interval_seconds: int
) -> int:
    """Give every tenant an operator approved a real root for an enabled, polling source on
    it, unless the tenant already has a source on that root. Returns the number created."""
    created = 0
    for root in roots:
        if root.fixtures or root.tenants is None:
            continue
        for tenant_id in sorted(root.tenants):
            existing = await conn.scalar(
                select(sources.c.id)
                .where(sources.c.tenant_id == tenant_id, sources.c.root == root.name)
                .limit(1)
            )
            if existing is not None:
                continue
            try:
                await create_source(
                    conn,
                    tenant_id,
                    name=root.name,
                    kind=root.kind,
                    root=root.name,
                    simulated=False,
                    enabled=True,
                    poll_interval_seconds=poll_interval_seconds,
                    created_by=ROOT_SOURCE_CREATOR,
                )
            except ConflictError:
                continue
            created += 1
    return created


async def queue_due_polls(conn: AsyncConnection) -> int:
    """Queue a `poll` run for every enabled polling source whose interval elapsed."""
    result = await conn.execute(
        text(
            """
            INSERT INTO import_runs (id, tenant_id, source_id, mode, status)
            SELECT gen_random_uuid(), s.tenant_id, s.id, 'poll', 'queued'
            FROM sources s
            WHERE s.enabled AND s.poll_interval_seconds IS NOT NULL
              AND s.kind <> 'normalized_batch'
              AND NOT EXISTS (
                SELECT 1 FROM import_runs r WHERE r.tenant_id = s.tenant_id
                  AND r.source_id = s.id
                  AND (r.status IN ('queued', 'running')
                       OR r.requested_at > now() - make_interval(secs => s.poll_interval_seconds)))
            ON CONFLICT DO NOTHING
            """
        )
    )
    return result.rowcount or 0


async def list_quarantine(
    conn: AsyncConnection,
    tenant_id: UUID,
    source_id: UUID,
    after: dict[str, Any] | None,
    limit: int,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    q = quarantine.c
    query = select(quarantine).where(q.tenant_id == tenant_id, q.source_id == source_id)
    if after:
        at, last_id = _parse(after["f"]), UUID(after["i"])
        query = query.where(or_(q.first_seen_at < at, and_(q.first_seen_at == at, q.id < last_id)))
    rows = list(
        (
            await conn.execute(query.order_by(q.first_seen_at.desc(), q.id.desc()).limit(limit + 1))
        ).all()
    )
    more = len(rows) > limit
    rows = rows[:limit]
    items = [
        {
            "id": str(row.id),
            "source_id": str(row.source_id),
            "file_id": row.file_id,
            "generation": row.generation,
            "line": row.line_no,
            "byte_offset": row.byte_offset,
            "size_bytes": row.size_bytes,
            "code": row.code,
            "detail": DETAILS.get(row.code, ""),
            "digest": row.digest,
            "first_seen_at": iso(row.first_seen_at),
        }
        for row in rows
    ]
    position = {"f": rows[-1].first_seen_at.isoformat(), "i": str(rows[-1].id)} if more else None
    return items, position


async def _project_rows(
    conn: AsyncConnection, tenant_id: UUID, keys: Sequence[str]
) -> dict[str, Row[Any]]:
    if not keys:
        return {}
    result = await conn.execute(
        select(projects).where(projects.c.tenant_id == tenant_id, projects.c.project_key.in_(keys))
    )
    return {row.project_key: row for row in result}


async def _source_agents(
    conn: AsyncConnection, tenant_id: UUID, source_ids: Sequence[UUID]
) -> dict[UUID, UUID | None]:
    if not source_ids:
        return {}
    result = await conn.execute(
        select(sources.c.id, sources.c.agent_id).where(
            sources.c.tenant_id == tenant_id, sources.c.id.in_(source_ids)
        )
    )
    return {row.id: row.agent_id for row in result}


def _label(key: str | None, project: Row[Any] | None) -> str | None:
    if key is None:
        return None
    if project is not None and project.alias:
        return str(project.alias)
    return identity.default_project_label(key)


async def session_views(
    conn: AsyncConnection, tenant_id: UUID, rows: Sequence[Row[Any]]
) -> list[dict[str, Any]]:
    project_rows = await _project_rows(
        conn, tenant_id, sorted({row.project_key for row in rows if row.project_key})
    )
    agents = await _source_agents(conn, tenant_id, sorted({row.first_source_id for row in rows}))
    views = []
    for row in rows:
        project = project_rows.get(row.project_key) if row.project_key else None
        if project is not None and project.agent_id:
            agent, mapping = project.agent_id, "project"
        elif agents.get(row.first_source_id):
            agent, mapping = agents[row.first_source_id], "source"
        else:
            agent, mapping = None, "unmapped"
        views.append(
            {
                "id": str(row.id),
                "kind": row.kind,
                "session_id": row.session_id,
                "project_key": row.project_key,
                "project_label": _label(row.project_key, project),
                "agent_id": str(agent) if agent else None,
                "mapping": mapping,
                "started_at": _iso(row.started_at),
                "ended_at": _iso(row.ended_at),
                "message_count": row.message_count,
                "usage_record_count": row.usage_record_count,
                "tool_call_count": row.tool_call_count,
                "tool_names": list(row.tool_names),
                "models": list(row.models),
                "revision": max(row.revision, 1),
                "source_ids": list(row.source_ids),
            }
        )
    return views


def _session_mapping_filter(tenant_id: UUID, mapped: bool | None, agent_id: UUID | None) -> Any:
    project_agent = (
        select(projects.c.agent_id)
        .where(
            projects.c.tenant_id == tenant_id,
            projects.c.project_key == sessions.c.project_key,
        )
        .scalar_subquery()
    )
    source_agent = (
        select(sources.c.agent_id)
        .where(sources.c.tenant_id == tenant_id, sources.c.id == sessions.c.first_source_id)
        .scalar_subquery()
    )
    effective = func.coalesce(project_agent, source_agent)
    conditions: list[ColumnElement[bool]] = []
    if mapped is True:
        conditions.append(effective.is_not(None))
    if mapped is False:
        conditions.append(effective.is_(None))
    if agent_id is not None:
        conditions.append(effective == agent_id)
    return and_(*conditions) if conditions else None


async def list_sessions(
    conn: AsyncConnection,
    tenant_id: UUID,
    after: dict[str, Any] | None,
    limit: int,
    *,
    kind: str | None,
    source_id: UUID | None,
    agent_id: UUID | None,
    mapped: bool | None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    s = sessions.c
    order_key = func.coalesce(s.started_at, s.created_at)
    query = select(sessions).where(s.tenant_id == tenant_id, s.revision > 0)
    if kind:
        query = query.where(s.kind == kind)
    if source_id:
        query = query.where(s.source_ids.contains([str(source_id)]))
    mapping = _session_mapping_filter(tenant_id, mapped, agent_id)
    if mapping is not None:
        query = query.where(mapping)
    if after:
        at, last_id = _parse(after["s"]), UUID(after["i"])
        query = query.where(or_(order_key < at, and_(order_key == at, s.id < last_id)))
    rows = list(
        (await conn.execute(query.order_by(order_key.desc(), s.id.desc()).limit(limit + 1))).all()
    )
    more = len(rows) > limit
    rows = rows[:limit]
    position = None
    if more:
        last = rows[-1]
        position = {"s": (last.started_at or last.created_at).isoformat(), "i": str(last.id)}
    return await session_views(conn, tenant_id, rows), position


async def get_session(
    conn: AsyncConnection, tenant_id: UUID, session_pk: UUID
) -> dict[str, Any] | None:
    row = (
        await conn.execute(
            select(sessions).where(
                sessions.c.tenant_id == tenant_id,
                sessions.c.id == session_pk,
                sessions.c.revision > 0,
            )
        )
    ).first()
    if row is None:
        return None
    return (await session_views(conn, tenant_id, [row]))[0]


def _project_view(row: Row[Any], count: int) -> dict[str, Any]:
    return {
        "project_key": row.project_key,
        "kind": row.kind,
        "label": identity.default_project_label(row.project_key),
        "alias": row.alias,
        "agent_id": str(row.agent_id) if row.agent_id else None,
        "session_count": count,
    }


async def _session_counts(
    conn: AsyncConnection, tenant_id: UUID, keys: Sequence[str]
) -> dict[str, int]:
    if not keys:
        return {}
    result = await conn.execute(
        select(sessions.c.project_key, func.count())
        .where(sessions.c.tenant_id == tenant_id, sessions.c.project_key.in_(keys))
        .group_by(sessions.c.project_key)
    )
    return {row[0]: int(row[1]) for row in result}


async def list_projects(
    conn: AsyncConnection, tenant_id: UUID, after: dict[str, Any] | None, limit: int
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    query = select(projects).where(projects.c.tenant_id == tenant_id)
    if after:
        query = query.where(projects.c.project_key > after["k"])
    rows = list((await conn.execute(query.order_by(projects.c.project_key).limit(limit + 1))).all())
    more = len(rows) > limit
    rows = rows[:limit]
    counts = await _session_counts(conn, tenant_id, [row.project_key for row in rows])
    items = [_project_view(row, counts.get(row.project_key, 0)) for row in rows]
    return items, ({"k": rows[-1].project_key} if more else None)


async def map_project(
    conn: AsyncConnection,
    tenant_id: UUID,
    key: str,
    *,
    agent_id: UUID | None,
    alias: str | None,
    updated_by: str,
) -> dict[str, Any] | None:
    row = (
        await conn.execute(
            update(projects)
            .where(projects.c.tenant_id == tenant_id, projects.c.project_key == key)
            .values(agent_id=agent_id, alias=alias, updated_by=updated_by, updated_at=func.now())
            .returning(projects)
        )
    ).first()
    if row is None:
        return None
    counts = await _session_counts(conn, tenant_id, [key])
    return _project_view(row, counts.get(key, 0))


async def export_boundary(conn: AsyncConnection, tenant_id: UUID) -> int:
    value = (
        await conn.execute(
            select(export_counters.c.last_sequence).where(export_counters.c.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    return int(value or 0)


def usage_view(row: Row[Any]) -> dict[str, Any]:
    tokens = {
        "input_uncached": row.input_uncached,
        "cache_read": row.cache_read,
        "cache_write": row.cache_write,
        "output": row.output,
        "reasoning": row.reasoning,
    }
    return {
        "usage_id": row.usage_id,
        "sequence": row.sequence,
        "source": {
            "kind": row.kind,
            "session_id": row.session_id,
            "agent_id": str(row.agent_id) if row.agent_id else None,
            "simulated": row.simulated,
        },
        "occurred_at": iso(row.occurred_at),
        "recorded_at": iso(row.settled_at),
        "provider": row.provider,
        "model": row.model,
        "invocation_id": row.invocation_id,
        "tokens": tokens,
        "missing_categories": [name for name in CATEGORIES if tokens[name] is None],
        "confirmed": row.confirmed,
        "reconciliation": row.reconciliation,
        "pricing": {
            "status": "unpriced",
            "currency": "USD",
            "rate_version": None,
            "estimated_cost": None,
        },
        "project_key": row.project_key,
        "source_id": str(row.source_id),
    }


async def usage_page(
    conn: AsyncConnection,
    tenant_id: UUID,
    *,
    after: int,
    boundary: int,
    occurred_from: datetime | None,
    occurred_to: datetime | None,
    limit: int,
) -> tuple[list[dict[str, Any]], int | None]:
    u = usage_records.c
    query = select(usage_records).where(
        u.tenant_id == tenant_id,
        u.sequence.is_not(None),
        u.sequence > after,
        u.sequence <= boundary,
    )
    if occurred_from is not None:
        query = query.where(u.occurred_at >= occurred_from)
    if occurred_to is not None:
        query = query.where(u.occurred_at < occurred_to)
    rows = list((await conn.execute(query.order_by(u.sequence).limit(limit + 1))).all())
    more = len(rows) > limit
    rows = rows[:limit]
    return [usage_view(row) for row in rows], (int(rows[-1].sequence) if more else None)


async def coverage(conn: AsyncConnection, tenant_id: UUID) -> dict[str, Any]:
    rows = (await conn.execute(select(sources).where(sources.c.tenant_id == tenant_id))).all()
    gaps = []
    for row in rows:
        status = await _status(conn, tenant_id, row)
        reason = None
        if not row.enabled:
            reason = "disabled"
        elif status["last_run"] is None and status["state"] in (
            "never_synced",
            "queued",
            "running",
        ):
            reason = "never_synced"
        elif status["last_run"] is not None and status["last_run"]["status"] == "failed":
            reason = "last_import_failed"
        elif status["pending_bytes"]:
            reason = "pending_partial_lines"
        if reason:
            gaps.append(
                {
                    "source_id": str(row.id),
                    "kind": row.kind,
                    "state": status["state"],
                    "last_sync_at": status["last_sync_at"],
                    "reason": reason,
                }
            )
    blocking = [gap for gap in gaps if gap["reason"] in ("never_synced", "last_import_failed")]
    return {"complete": not blocking, "sources": gaps}
