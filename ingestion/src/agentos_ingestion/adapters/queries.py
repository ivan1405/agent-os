"""Read and management queries. Every statement filters on the caller's tenant."""

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID, uuid4

from agentos_messaging.envelope import EventEnvelope
from agentos_messaging.outbox import enqueue
from sqlalchemy import ColumnElement, Row, and_, exists, func, or_, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection

from agentos_ingestion.adapters.remote_connections import REMOTE_KINDS
from agentos_ingestion.adapters.store import iso
from agentos_ingestion.adapters.tables import (
    event_outbox,
    export_counters,
    import_runs,
    projects,
    quarantine,
    sessions,
    source_files,
    sources,
    usage_records,
)
from agentos_ingestion.config import MODULE_ID, RootConfig
from agentos_ingestion.domain import project_meta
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
        "imported_by": row.imported_by,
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
    imported_by: str | None = None,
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
                    imported_by=imported_by,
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
    query = select(sources).where(
        sources.c.tenant_id == tenant_id, sources.c.kind.not_in(REMOTE_KINDS)
    )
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
    it, unless the tenant already has a source on that root. Returns the number created.
    Root sources with no recorded owner are attributed to the root's owner."""
    created = 0
    for root in roots:
        if root.fixtures or root.tenants is None:
            continue
        if root.owner is not None:
            await conn.execute(
                update(sources)
                .where(
                    sources.c.tenant_id.in_(sorted(root.tenants)),
                    sources.c.root == root.name,
                    sources.c.imported_by.is_(None),
                )
                .values(imported_by=root.owner, updated_at=func.now())
            )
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
                    imported_by=root.owner,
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
              AND s.root IS NOT NULL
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


async def _source_rows(
    conn: AsyncConnection, tenant_id: UUID, source_ids: Sequence[UUID]
) -> dict[UUID, Row[Any]]:
    if not source_ids:
        return {}
    result = await conn.execute(
        select(sources.c.id, sources.c.agent_id, sources.c.imported_by).where(
            sources.c.tenant_id == tenant_id, sources.c.id.in_(source_ids)
        )
    )
    return {row.id: row for row in result}


_NO_TOKENS: dict[str, int | None] = dict.fromkeys(CATEGORIES)


def _token_sums(row: Any) -> dict[str, int | None]:
    """Sums of reported counts; a category no record reported stays null, never zero."""
    return {name: None if row[name] is None else int(row[name]) for name in CATEGORIES}


async def _session_tokens(
    conn: AsyncConnection, tenant_id: UUID, session_pks: Sequence[UUID]
) -> dict[UUID, dict[str, int | None]]:
    if not session_pks:
        return {}
    u = usage_records.c
    result = await conn.execute(
        select(u.session_pk, *(func.sum(u[name]).label(name) for name in CATEGORIES))
        .where(u.tenant_id == tenant_id, u.session_pk.in_(session_pks))
        .group_by(u.session_pk)
    )
    return {row.session_pk: _token_sums(row._mapping) for row in result}


def _label(key: str | None, project: Row[Any] | None) -> str | None:
    if key is None:
        return None
    return project_meta.effective_label(
        key,
        alias=project.alias if project is not None else None,
        repository=project.repository if project is not None else None,
        display_name=project.display_name if project is not None else None,
    )


async def session_views(
    conn: AsyncConnection, tenant_id: UUID, rows: Sequence[Row[Any]]
) -> list[dict[str, Any]]:
    project_rows = await _project_rows(
        conn, tenant_id, sorted({row.project_key for row in rows if row.project_key})
    )
    owners = await _source_rows(conn, tenant_id, sorted({row.first_source_id for row in rows}))
    tokens = await _session_tokens(conn, tenant_id, [row.id for row in rows])
    views = []
    for row in rows:
        project = project_rows.get(row.project_key) if row.project_key else None
        source = owners.get(row.first_source_id)
        if project is not None and project.agent_id:
            agent, mapping = project.agent_id, "project"
        elif source is not None and source.agent_id:
            agent, mapping = source.agent_id, "source"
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
                "tokens": tokens.get(row.id, _NO_TOKENS),
                "revision": max(row.revision, 1),
                "source_ids": list(row.source_ids),
                "imported_by": source.imported_by if source is not None else None,
            }
        )
    return views


def _effective_agent(tenant_id: UUID) -> Any:
    """The agent a session belongs to: its project's mapping, else its first source's."""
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
    return func.coalesce(project_agent, source_agent)


def _session_mapping_filter(tenant_id: UUID, mapped: bool | None, agent_id: UUID | None) -> Any:
    effective = _effective_agent(tenant_id)
    conditions: list[ColumnElement[bool]] = []
    if mapped is True:
        conditions.append(effective.is_not(None))
    if mapped is False:
        conditions.append(effective.is_(None))
    if agent_id is not None:
        conditions.append(effective == agent_id)
    return and_(*conditions) if conditions else None


def _session_scope(
    tenant_id: UUID, kind: str | None, imported_by: str | None
) -> list[ColumnElement[bool]]:
    s = sessions.c
    conditions = [s.tenant_id == tenant_id, s.revision > 0]
    if kind:
        conditions.append(s.kind == kind)
    if imported_by is not None:
        conditions.append(
            exists().where(
                sources.c.tenant_id == tenant_id,
                sources.c.id == s.first_source_id,
                sources.c.imported_by == imported_by,
            )
        )
    return conditions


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
    project_key: str | None = None,
    imported_by: str | None = None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    s = sessions.c
    order_key = func.coalesce(s.started_at, s.created_at)
    query = select(sessions).where(*_session_scope(tenant_id, kind, imported_by))
    if project_key == "none":
        query = query.where(s.project_key.is_(None))
    elif project_key:
        query = query.where(s.project_key == project_key)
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
        "label": project_meta.default_label(
            row.project_key, repository=row.repository, display_name=row.display_name
        ),
        "alias": row.alias,
        "repository": row.repository,
        "remote_host": row.remote_host,
        "branch": row.branch,
        "agent_id": str(row.agent_id) if row.agent_id else None,
        "session_count": count,
    }


async def list_session_projects(
    conn: AsyncConnection,
    tenant_id: UUID,
    after: dict[str, Any] | None,
    limit: int,
    *,
    kind: str | None,
    imported_by: str | None,
    mapped: bool | None,
) -> tuple[list[dict[str, Any]], dict[str, Any] | None]:
    s, p, u = sessions.c, projects.c, usage_records.c
    scope = _session_scope(tenant_id, kind, imported_by)
    mapping = _session_mapping_filter(tenant_id, mapped, None)
    if mapping is not None:
        scope.append(mapping)
    filtered = (
        select(s.id, s.project_key, s.kind, s.session_id, s.started_at, s.ended_at, s.created_at)
        .where(*scope)
        .cte()
    )
    f = filtered.c
    last_activity = func.max(func.coalesce(f.ended_at, f.started_at, f.created_at))
    sort_key = func.coalesce(f.project_key, "")
    stats = select(
        f.project_key, last_activity.label("last_activity_at"), func.count().label("session_count")
    ).group_by(f.project_key)
    if after:
        at, key = _parse(after["s"]), after["k"]
        stats = stats.having(or_(last_activity < at, and_(last_activity == at, sort_key < key)))
    page = stats.order_by(last_activity.desc(), sort_key.desc()).limit(limit + 1).cte()
    g = page.c
    page_sessions = filtered.join(page, f.project_key.is_not_distinct_from(g.project_key))
    members = (
        select(
            f.project_key, func.jsonb_agg(func.jsonb_build_array(f.kind, f.session_id)).label("ids")
        )
        .select_from(page_sessions)
        .group_by(f.project_key)
        .cte()
    )
    usage = (
        select(
            f.project_key,
            func.min(u.occurred_at).label("first_usage_at"),
            func.max(u.occurred_at).label("last_usage_at"),
            *(func.sum(u[name]).label(name) for name in CATEGORIES),
        )
        .select_from(page_sessions.join(usage_records, u.session_pk == f.id))
        .where(u.tenant_id == tenant_id)
        .group_by(f.project_key)
        .cte()
    )
    rows = (
        await conn.execute(
            select(
                page,
                p.alias,
                p.repository,
                p.display_name,
                p.branch,
                members.c.ids,
                usage.c.first_usage_at,
                usage.c.last_usage_at,
                *(usage.c[name] for name in CATEGORIES),
            )
            .select_from(page)
            .join(members, members.c.project_key.is_not_distinct_from(g.project_key))
            .outerjoin(usage, usage.c.project_key.is_not_distinct_from(g.project_key))
            .outerjoin(projects, and_(p.tenant_id == tenant_id, p.project_key == g.project_key))
            .order_by(g.last_activity_at.desc(), func.coalesce(g.project_key, "").desc())
        )
    ).all()
    items = []
    for row in rows[:limit]:
        by_tool: dict[str, list[str]] = {}
        for tool, session_id in row.ids:
            by_tool.setdefault(tool, []).append(session_id)
        items.append(
            {
                "project_key": row.project_key,
                "label": _label(row.project_key, row),
                "repository": row.repository,
                "branch": row.branch,
                "session_count": row.session_count,
                "last_activity_at": iso(row.last_activity_at),
                "first_usage_at": _iso(row.first_usage_at),
                "last_usage_at": _iso(row.last_usage_at),
                "tokens": _token_sums(row._mapping),
                "members": [
                    {"kind": tool, "session_ids": sorted(ids)}
                    for tool, ids in sorted(by_tool.items())
                ],
            }
        )
    last = rows[limit - 1] if len(rows) > limit else None
    position = (
        {"s": last.last_activity_at.isoformat(), "k": last.project_key or ""} if last else None
    )
    return items, position


async def get_project(conn: AsyncConnection, tenant_id: UUID, key: str) -> dict[str, Any] | None:
    row = (
        await conn.execute(
            select(projects).where(projects.c.tenant_id == tenant_id, projects.c.project_key == key)
        )
    ).first()
    if row is None:
        return None
    s = sessions.c
    stats = (
        await conn.execute(
            select(
                func.count().label("session_count"),
                func.coalesce(func.sum(s.message_count), 0).label("message_count"),
                func.coalesce(func.sum(s.tool_call_count), 0).label("tool_call_count"),
                func.coalesce(func.sum(s.usage_record_count), 0).label("usage_record_count"),
                func.min(s.started_at).label("first_seen_at"),
                func.max(func.coalesce(s.ended_at, s.started_at)).label("last_seen_at"),
            ).where(s.tenant_id == tenant_id, s.project_key == key, s.revision > 0)
        )
    ).one()
    model_col = func.jsonb_array_elements_text(s.models).label("model")
    models = sorted(
        (
            await conn.execute(
                select(model_col)
                .where(s.tenant_id == tenant_id, s.project_key == key, s.revision > 0)
                .distinct()
            )
        ).scalars()
    )
    tool_col = func.jsonb_array_elements_text(s.tool_names).label("tool")
    tool_names = sorted(
        (
            await conn.execute(
                select(tool_col)
                .where(s.tenant_id == tenant_id, s.project_key == key, s.revision > 0)
                .distinct()
            )
        ).scalars()
    )
    session_ids = list(
        (
            await conn.execute(
                select(s.session_id)
                .where(s.tenant_id == tenant_id, s.project_key == key, s.revision > 0)
                .order_by(func.coalesce(s.started_at, s.created_at).desc(), s.id.desc())
            )
        ).scalars()
    )
    u = usage_records.c
    token_row = (
        await conn.execute(
            select(*(func.sum(u[name]).label(name) for name in CATEGORIES)).where(
                u.tenant_id == tenant_id, u.project_key == key
            )
        )
    ).first()
    tokens = _token_sums(token_row._mapping) if token_row is not None else dict(_NO_TOKENS)
    return {
        **_project_view(row, int(stats.session_count)),
        "message_count": int(stats.message_count),
        "tool_call_count": int(stats.tool_call_count),
        "usage_record_count": int(stats.usage_record_count),
        "tool_names": tool_names,
        "models": models,
        "tokens": tokens,
        "first_seen_at": _iso(stats.first_seen_at),
        "last_seen_at": _iso(stats.last_seen_at),
        "session_ids": session_ids,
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


TOOL_KINDS = ("claude_code", "codex", "copilot")


async def list_tools(conn: AsyncConnection, tenant_id: UUID) -> list[dict[str, Any]]:
    """Coding tools seen in this tenant's sources or sessions, with their activity and mapping."""
    s = sessions.c
    activity = {
        row.kind: row
        for row in await conn.execute(
            select(
                s.kind,
                func.count().label("session_count"),
                func.count().filter(_session_mapping_filter(tenant_id, True, None)).label("mapped"),
                func.count(func.distinct(s.project_key)).label("project_count"),
                func.min(s.started_at).label("first_active_at"),
                func.max(func.coalesce(s.ended_at, s.started_at)).label("last_active_at"),
            )
            .where(s.tenant_id == tenant_id, s.revision > 0)
            .group_by(s.kind)
        )
    }
    u = usage_records.c
    tokens = {
        row.kind: row
        for row in await conn.execute(
            select(u.kind, *(func.sum(u[name]).label(name) for name in CATEGORIES))
            .where(u.tenant_id == tenant_id)
            .group_by(u.kind)
        )
    }
    model = func.jsonb_array_elements_text(s.models).label("model")
    models: dict[str, list[str]] = {}
    for row in await conn.execute(
        select(s.kind, model).where(s.tenant_id == tenant_id, s.revision > 0).distinct()
    ):
        models.setdefault(row.kind, []).append(row.model)
    bound: dict[str, list[Any]] = {}
    for source in await conn.execute(
        select(sources.c.id, sources.c.kind, sources.c.agent_id, sources.c.simulated)
        .where(sources.c.tenant_id == tenant_id, sources.c.kind.in_(TOOL_KINDS))
        .order_by(sources.c.created_at, sources.c.id)
    ):
        bound.setdefault(source.kind, []).append(source)
    items = []
    for kind in sorted(set(activity) | set(bound)):
        stats = activity.get(kind)
        sums = tokens.get(kind)
        agents = {row.agent_id for row in bound.get(kind, [])}
        agent = agents.pop() if len(agents) == 1 else None
        items.append(
            {
                "kind": kind,
                "agent_id": str(agent) if agent else None,
                "sources": [
                    {
                        "id": str(row.id),
                        "agent_id": str(row.agent_id) if row.agent_id else None,
                        "simulated": row.simulated,
                    }
                    for row in bound.get(kind, [])
                ],
                "session_count": stats.session_count if stats else 0,
                "mapped_session_count": stats.mapped if stats else 0,
                "project_count": stats.project_count if stats else 0,
                "first_active_at": _iso(stats.first_active_at) if stats else None,
                "last_active_at": _iso(stats.last_active_at) if stats else None,
                "models": sorted(models.get(kind, [])),
                "tokens": _token_sums(sums._mapping) if sums else _NO_TOKENS,
            }
        )
    return sorted(items, key=lambda item: (-int(item["session_count"]), str(item["kind"])))


async def map_project(
    conn: AsyncConnection,
    tenant_id: UUID,
    key: str,
    *,
    changes: dict[str, Any],
    updated_by: str,
) -> dict[str, Any] | None:
    values: dict[str, Any] = {"updated_by": updated_by, "updated_at": func.now()}
    if "agent_id" in changes:
        values["agent_id"] = changes["agent_id"]
    if "alias" in changes:
        values["alias"] = changes["alias"]
    row = (
        await conn.execute(
            update(projects)
            .where(projects.c.tenant_id == tenant_id, projects.c.project_key == key)
            .values(**values)
            .returning(projects)
        )
    ).first()
    if row is None:
        return None
    counts = await _session_counts(conn, tenant_id, [key])
    return _project_view(row, counts.get(key, 0))


ATTRIBUTION_BATCH = 500


async def reattribute(
    conn: AsyncConnection,
    tenant_id: UUID,
    *,
    source_id: UUID | None = None,
    project_key: str | None = None,
    correlation_id: str | None = None,
) -> int:
    """After a source or project mapping changed: point the published usage of its sessions at
    their current agent and publish usage.attributed.v1 so FinOps and Observability follow.
    Usage that is not published yet picks up the mapping when it is. Returns the sessions moved."""
    s, u = sessions.c, usage_records.c
    scope = (
        s.first_source_id == source_id if source_id is not None else s.project_key == project_key
    )
    current = (
        select(s.id, s.kind, s.session_id, _effective_agent(tenant_id).label("agent_id"))
        .where(s.tenant_id == tenant_id, scope)
        .subquery()
    )
    moved = exists(
        select(u.id).where(
            u.tenant_id == tenant_id,
            u.session_pk == current.c.id,
            u.sequence.is_not(None),
            u.agent_id.is_distinct_from(current.c.agent_id),
        )
    )
    rows = (
        await conn.execute(
            select(current).where(moved).order_by(current.c.kind, current.c.session_id)
        )
    ).all()
    groups: dict[tuple[str, UUID | None], list[Row[Any]]] = {}
    for row in rows:
        groups.setdefault((row.kind, row.agent_id), []).append(row)
    for (kind, agent), members in groups.items():
        for start in range(0, len(members), ATTRIBUTION_BATCH):
            batch = members[start : start + ATTRIBUTION_BATCH]
            await conn.execute(
                update(usage_records)
                .where(
                    u.tenant_id == tenant_id,
                    u.session_pk.in_([row.id for row in batch]),
                    u.sequence.is_not(None),
                )
                .values(agent_id=agent, updated_at=func.now())
            )
            envelope = EventEnvelope.new(
                "usage.attributed.v1",
                producer=MODULE_ID,
                tenant_id=tenant_id,
                correlation_id=correlation_id,
                data={
                    "source": kind,
                    "session_ids": [row.session_id for row in batch],
                    "agent_id": str(agent) if agent else None,
                },
            )
            await enqueue(conn, event_outbox, envelope)
    return len(rows)


async def export_boundary(conn: AsyncConnection, tenant_id: UUID) -> int:
    value = (
        await conn.execute(
            select(export_counters.c.last_sequence).where(export_counters.c.tenant_id == tenant_id)
        )
    ).scalar_one_or_none()
    return int(value or 0)


def usage_view(row: Row[Any], owners: dict[UUID, str | None]) -> dict[str, Any]:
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
            "imported_by": owners.get(row.source_id),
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
    owners = {
        key: row.imported_by
        for key, row in (
            await _source_rows(conn, tenant_id, sorted({row.source_id for row in rows}))
        ).items()
    }
    items = [usage_view(row, owners) for row in rows]
    return items, (int(rows[-1].sequence) if more else None)


async def coverage(conn: AsyncConnection, tenant_id: UUID) -> dict[str, Any]:
    rows = (
        await conn.execute(
            select(sources).where(
                sources.c.tenant_id == tenant_id, sources.c.kind.not_in(REMOTE_KINDS)
            )
        )
    ).all()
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
