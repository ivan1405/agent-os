"""Write path: one chunk of normalized rows, its checkpoint and its outbox events per call.

Callers run every function inside one transaction (`engine.begin()`).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any
from uuid import UUID, uuid4

from agentos_messaging.envelope import EventEnvelope
from agentos_messaging.outbox import enqueue
from sqlalchemy import bindparam, func, literal_column, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncConnection

from agentos_ingestion.adapters.tables import (
    event_outbox,
    export_counters,
    projects,
    quarantine,
    records,
    sessions,
    source_files,
    sources,
    usage_records,
)
from agentos_ingestion.config import MODULE_ID
from agentos_ingestion.domain import identity, project_meta
from agentos_ingestion.domain.checkpoints import Checkpoint
from agentos_ingestion.domain.diagnostics import QuarantineCode
from agentos_ingestion.domain.project_meta import ProjectMetadata
from agentos_ingestion.domain.records import LineResult, UsageObservation
from agentos_ingestion.domain.tokens import TokenCounts

PRICING_UNPRICED: dict[str, Any] = {
    "status": "unpriced",
    "currency": "USD",
    "rate_version": None,
    "estimated_cost": None,
}


def iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class SourceRef:
    id: UUID
    tenant_id: UUID
    kind: str
    simulated: bool


@dataclass(slots=True)
class LineItem:
    """One input row and what became of it. `kind` is the tool the row belongs to."""

    kind: str
    line_no: int
    byte_offset: int
    size: int
    digest: str
    result: LineResult | None = None
    quarantine: QuarantineCode | None = None


@dataclass(frozen=True, slots=True)
class FilePosition:
    file_pk: UUID
    file_id: str
    relative_path: str
    checkpoint: Checkpoint
    pending_bytes: int
    status: str = "active"


@dataclass(slots=True)
class Counts:
    accepted: int = 0
    duplicate: int = 0
    skipped: int = 0
    failed: int = 0

    def add(self, other: "Counts") -> None:
        self.accepted += other.accepted
        self.duplicate += other.duplicate
        self.skipped += other.skipped
        self.failed += other.failed


@dataclass(slots=True)
class ChunkOutcome:
    counts: Counts = field(default_factory=Counts)
    usage_recorded: int = 0
    open_usage: list[str] = field(default_factory=list)
    line_outcomes: list[str] = field(default_factory=list)


def _merge(observations: Iterable[UsageObservation]) -> UsageObservation:
    """Several snapshots of one call: keep the one with the greatest output (first on ties)."""
    items = list(observations)
    best = items[0]
    for item in items[1:]:
        if (item.tokens.output or -1) > (best.tokens.output or -1):
            best = item
    if len(items) > 1:
        return UsageObservation(
            best.identity_scope,
            best.identity,
            best.session_id,
            best.invocation_id,
            best.occurred_at,
            best.provider,
            best.model,
            best.tokens,
            "max_snapshot",
            best.open,
        )
    return best


async def _upsert_sessions(
    conn: AsyncConnection,
    source: SourceRef,
    wanted: dict[tuple[str, str], tuple[str | None, ProjectMetadata | None]],
) -> dict[tuple[str, str], tuple[UUID, str | None]]:
    if not wanted:
        return {}
    tenant = source.tenant_id
    rows = []
    project_rows: dict[str, dict[str, Any]] = {}
    project_metas: dict[str, ProjectMetadata] = {}
    for (kind, session_id), (project, meta) in sorted(wanted.items()):
        key = identity.project_key(tenant, kind, project) if project else None
        rows.append(
            {
                "id": uuid4(),
                "tenant_id": tenant,
                "kind": kind,
                "session_id": session_id,
                "project_key": key,
                "first_source_id": source.id,
                "source_ids": [str(source.id)],
            }
        )
        if key:
            if meta is not None:
                prev = project_metas.get(key)
                project_metas[key] = prev.merge(meta) if prev is not None else meta
            merged = project_metas.get(key)
            project_rows[key] = {
                "tenant_id": tenant,
                "project_key": key,
                "kind": kind,
                "display_name": merged.display_name if merged else None,
                "repository": merged.repository if merged else None,
                "remote_host": merged.remote_host if merged else None,
                "branch": merged.branch if merged else None,
            }
    if project_rows:
        insert_projects = pg_insert(projects).values(list(project_rows.values()))
        excluded_p = insert_projects.excluded
        await conn.execute(
            insert_projects.on_conflict_do_update(
                constraint="pk_projects",
                set_={
                    "display_name": func.coalesce(excluded_p.display_name, projects.c.display_name),
                    "repository": func.coalesce(excluded_p.repository, projects.c.repository),
                    "remote_host": func.coalesce(excluded_p.remote_host, projects.c.remote_host),
                    "branch": func.coalesce(excluded_p.branch, projects.c.branch),
                    "updated_at": func.now(),
                },
            )
        )
    insert_sessions = pg_insert(sessions).values(rows)
    statement = insert_sessions.on_conflict_do_update(
        constraint="uq_sessions_tenant_session",
        set_={
            "project_key": func.coalesce(
                sessions.c.project_key, insert_sessions.excluded.project_key
            ),
            "source_ids": text(
                "CASE WHEN sessions.source_ids @> excluded.source_ids THEN sessions.source_ids "
                "ELSE sessions.source_ids || excluded.source_ids END"
            ),
            "updated_at": func.now(),
        },
    ).returning(sessions.c.id, sessions.c.kind, sessions.c.session_id, sessions.c.project_key)
    result = await conn.execute(statement)
    return {(row.kind, row.session_id): (row.id, row.project_key) for row in result}


async def persist_chunk(
    conn: AsyncConnection,
    source: SourceRef,
    items: Sequence[LineItem],
    *,
    run_id: UUID,
    file: FilePosition | None,
    open_usage: Sequence[str] = (),
    settle_all: bool = False,
) -> ChunkOutcome:
    """Store records, usage, quarantine, settlement events and the checkpoint atomically."""
    tenant = source.tenant_id
    outcome = ChunkOutcome()
    wanted: dict[tuple[str, str], tuple[str | None, ProjectMetadata | None]] = {}
    for item in items:
        result = item.result
        if result is None:
            continue
        if result.session is not None:
            key = (item.kind, result.session.session_id)
            project, meta = wanted.get(key, (None, None))
            merged_meta = (
                meta.merge(result.session.project_meta)
                if meta is not None
                else result.session.project_meta
            )
            wanted[key] = (project or result.session.project, merged_meta)
        for record in result.records:
            wanted.setdefault((item.kind, record.session_id), (None, None))
        for usage in result.usage:
            wanted.setdefault((item.kind, usage.session_id), (None, None))
    session_info = await _upsert_sessions(conn, source, wanted)

    record_rows: dict[tuple[str, str], dict[str, Any]] = {}
    line_records: list[list[tuple[str, str]]] = []
    grouped: dict[str, list[UsageObservation]] = {}
    usage_kind: dict[str, str] = {}
    line_usage: list[list[str]] = []
    ordered_usage: list[tuple[str, UsageObservation]] = []
    for item in items:
        keys: list[tuple[str, str]] = []
        ids: list[str] = []
        if item.result is not None:
            for record in item.result.records:
                key = (item.kind, identity.record_hash(item.kind, record.record_key))
                keys.append(key)
                record_rows.setdefault(
                    key,
                    {
                        "tenant_id": tenant,
                        "kind": item.kind,
                        "record_hash": key[1],
                        "session_pk": session_info[(item.kind, record.session_id)][0],
                        "role": record.role,
                        "occurred_at": record.occurred_at,
                        "tool_name": record.tool_name,
                        "model": record.model,
                        "source_id": source.id,
                    },
                )
            for usage in item.result.usage:
                usage_id = identity.usage_id(
                    tenant, item.kind, usage.identity_scope, usage.identity
                )
                ids.append(usage_id)
                grouped.setdefault(usage_id, []).append(usage)
                usage_kind[usage_id] = item.kind
                ordered_usage.append((usage_id, usage))
        line_records.append(keys)
        line_usage.append(ids)

    new_records: set[tuple[str, str]] = set()
    if record_rows:
        inserted = await conn.execute(
            pg_insert(records)
            .values([record_rows[key] for key in sorted(record_rows)])
            .on_conflict_do_nothing()
            .returning(records.c.kind, records.c.record_hash)
        )
        new_records = {(row.kind, row.record_hash) for row in inserted}

    inserted_usage: set[str] = set()
    changed_usage: set[str] = set()
    if grouped:
        usage_rows = []
        for usage_id in sorted(grouped):
            observation = _merge(grouped[usage_id])
            kind = usage_kind[usage_id]
            session_pk, session_project_key = session_info[(kind, observation.session_id)]
            usage_rows.append(
                {
                    "id": uuid4(),
                    "tenant_id": tenant,
                    "usage_id": usage_id,
                    "kind": kind,
                    "session_pk": session_pk,
                    "session_id": observation.session_id,
                    "invocation_id": observation.invocation_id,
                    "provider": observation.provider,
                    "model": observation.model,
                    "occurred_at": observation.occurred_at,
                    "input_uncached": observation.tokens.input_uncached,
                    "cache_read": observation.tokens.cache_read,
                    "cache_write": observation.tokens.cache_write,
                    "output": observation.tokens.output,
                    "reasoning": observation.tokens.reasoning,
                    "reconciliation": observation.reconciliation,
                    "project_key": session_project_key,
                    "source_id": source.id,
                    "simulated": source.simulated,
                }
            )
        insert_usage = pg_insert(usage_records).values(usage_rows)
        excluded = insert_usage.excluded
        upsert = insert_usage.on_conflict_do_update(
            constraint="uq_usage_tenant_usage_id",
            set_={
                "input_uncached": excluded.input_uncached,
                "cache_read": excluded.cache_read,
                "cache_write": excluded.cache_write,
                "output": excluded.output,
                "reasoning": excluded.reasoning,
                "occurred_at": excluded.occurred_at,
                "reconciliation": "max_snapshot",
                "updated_at": func.now(),
            },
            where=(usage_records.c.settled_at.is_(None))
            & (func.coalesce(excluded.output, -1) > func.coalesce(usage_records.c.output, -1)),
        ).returning(usage_records.c.usage_id, literal_column("(xmax = 0)").label("inserted"))
        for row in await conn.execute(upsert):
            (inserted_usage if row.inserted else changed_usage).add(row.usage_id)

    quarantine_rows = []
    for item, keys, ids in zip(items, line_records, line_usage, strict=True):
        if item.quarantine is not None:
            outcome.counts.failed += 1
            outcome.line_outcomes.append("failed")
            quarantine_rows.append(
                {
                    "id": uuid4(),
                    "tenant_id": tenant,
                    "source_id": source.id,
                    "file_id": file.file_id if file else None,
                    "generation": file.checkpoint.generation if file else 1,
                    "line_no": item.line_no,
                    "byte_offset": item.byte_offset,
                    "size_bytes": item.size,
                    "code": item.quarantine,
                    "digest": item.digest,
                }
            )
        elif item.result is None or (item.result.empty and not item.result.duplicate):
            outcome.counts.skipped += 1
            outcome.line_outcomes.append("skipped")
        elif any(key in new_records for key in keys) or any(i in inserted_usage for i in ids):
            outcome.counts.accepted += 1
            outcome.line_outcomes.append("accepted")
        else:
            outcome.counts.duplicate += 1
            outcome.line_outcomes.append("duplicate")
    if quarantine_rows:
        statement = pg_insert(quarantine).values(quarantine_rows)
        await conn.execute(
            statement.on_conflict_do_update(
                constraint="uq_quarantine_position",
                set_={"seen_count": quarantine.c.seen_count + 1, "last_seen_at": func.now()},
            )
        )

    still_open: list[str] = []
    if ordered_usage:
        last_id, last_observation = ordered_usage[-1]
        if last_observation.open:
            still_open = [last_id]
    else:
        still_open = list(open_usage)
    if settle_all:
        still_open = []
    to_settle = (set(open_usage) | set(grouped)) - set(still_open)
    await settle(conn, tenant, to_settle, correlation_id=str(run_id))
    outcome.open_usage = still_open
    outcome.usage_recorded = len(inserted_usage)

    touched = {record_rows[key]["session_pk"] for key in new_records if key in record_rows} | {
        session_info[(usage_kind[usage_id], grouped[usage_id][0].session_id)][0]
        for usage_id in inserted_usage | changed_usage
    }
    if touched:
        await conn.execute(
            update(sessions)
            .where(sessions.c.tenant_id == tenant, sessions.c.id.in_(sorted(touched)))
            .values(dirty=True, updated_at=func.now())
        )
    if file is not None:
        await save_checkpoint(conn, source, file, still_open)
    return outcome


async def save_checkpoint(
    conn: AsyncConnection, source: SourceRef, file: FilePosition, open_usage: Sequence[str]
) -> None:
    point = file.checkpoint
    values = {
        "generation": point.generation,
        "byte_offset": point.offset,
        "line_no": point.line_no,
        "size": point.size,
        "mtime_ns": point.mtime_ns,
        "inode": point.inode,
        "device": point.device,
        "head_digest": point.head_digest,
        "head_len": point.head_len,
        "pending_bytes": file.pending_bytes,
        "parser_state": point.state,
        "open_usage": list(open_usage),
        "status": file.status,
    }
    statement = pg_insert(source_files).values(
        id=file.file_pk,
        tenant_id=source.tenant_id,
        source_id=source.id,
        relative_path=file.relative_path,
        file_id=file.file_id,
        **values,
    )
    await conn.execute(
        statement.on_conflict_do_update(
            constraint="uq_source_files_path", set_={**values, "updated_at": func.now()}
        )
    )


async def mark_file(conn: AsyncConnection, tenant_id: UUID, file_pk: UUID, status: str) -> None:
    await conn.execute(
        update(source_files)
        .where(source_files.c.tenant_id == tenant_id, source_files.c.id == file_pk)
        .values(status=status, updated_at=func.now())
    )


async def settle(
    conn: AsyncConnection, tenant_id: UUID, usage_ids: Iterable[str], *, correlation_id: str
) -> int:
    """Give unsettled usage export sequence numbers and publish each as usage.recorded.v1.

    The per-tenant counter row is locked until commit, so sequences become visible in
    commit order and an export snapshot never has gaps that fill in later.
    """
    ids = sorted(set(usage_ids))
    if not ids:
        return 0
    rows = (
        await conn.execute(
            select(usage_records)
            .where(
                usage_records.c.tenant_id == tenant_id,
                usage_records.c.usage_id.in_(ids),
                usage_records.c.settled_at.is_(None),
            )
            .order_by(usage_records.c.occurred_at, usage_records.c.usage_id)
            .with_for_update()
        )
    ).all()
    if not rows:
        return 0
    counter = pg_insert(export_counters).values(tenant_id=tenant_id, last_sequence=len(rows))
    last = (
        await conn.execute(
            counter.on_conflict_do_update(
                index_elements=[export_counters.c.tenant_id],
                set_={"last_sequence": export_counters.c.last_sequence + len(rows)},
            ).returning(export_counters.c.last_sequence)
        )
    ).scalar_one()
    first = last - len(rows) + 1

    keys = sorted({row.project_key for row in rows if row.project_key})
    project_agents: dict[str, UUID] = {}
    if keys:
        project_agents = {
            row.project_key: row.agent_id
            for row in await conn.execute(
                select(projects.c.project_key, projects.c.agent_id).where(
                    projects.c.tenant_id == tenant_id,
                    projects.c.project_key.in_(keys),
                    projects.c.agent_id.is_not(None),
                )
            )
        }
    source_ids = sorted({row.source_id for row in rows})
    source_rows = {
        row.id: row
        for row in await conn.execute(
            select(sources.c.id, sources.c.agent_id, sources.c.imported_by).where(
                sources.c.tenant_id == tenant_id, sources.c.id.in_(source_ids)
            )
        )
    }
    source_agents = {key: row.agent_id for key, row in source_rows.items() if row.agent_id}
    settled_at = datetime.now(UTC)
    updates = []
    events = []
    for index, row in enumerate(rows):
        tokens = TokenCounts(
            row.input_uncached, row.cache_read, row.cache_write, row.output, row.reasoning
        )
        confirmed = tokens.complete
        agent = project_agents.get(row.project_key or "") or source_agents.get(row.source_id)
        updates.append(
            {
                "b_id": row.id,
                "b_sequence": first + index,
                "b_confirmed": confirmed,
                "b_agent": agent,
                "b_settled": settled_at,
            }
        )
        events.append(
            EventEnvelope.new(
                "usage.recorded.v1",
                producer=MODULE_ID,
                tenant_id=tenant_id,
                correlation_id=correlation_id,
                occurred_at=settled_at,
                event_id=identity.usage_event_id(tenant_id, row.usage_id),
                data={
                    "usage_id": row.usage_id,
                    "source": {
                        "kind": row.kind,
                        "run_id": None,
                        "session_id": row.session_id,
                        "agent_id": str(agent) if agent else None,
                        "agent_version": None,
                        "simulated": row.simulated,
                        "imported_by": source_rows[row.source_id].imported_by
                        if row.source_id in source_rows
                        else None,
                    },
                    "occurred_at": iso(row.occurred_at),
                    "provider": row.provider,
                    "model": row.model,
                    "tokens": tokens.event_payload(),
                    "missing_categories": tokens.missing_categories,
                    "pricing": dict(PRICING_UNPRICED),
                },
            )
        )
    await conn.execute(
        update(usage_records)
        .where(usage_records.c.id == bindparam("b_id"))
        .values(
            sequence=bindparam("b_sequence"),
            confirmed=bindparam("b_confirmed"),
            agent_id=bindparam("b_agent"),
            settled_at=bindparam("b_settled"),
            updated_at=bindparam("b_settled"),
        ),
        updates,
    )
    for envelope in events:
        await enqueue(conn, event_outbox, envelope)
    return len(rows)


_REFRESH = text(
    """
    UPDATE sessions AS s SET
      message_count = agg.message_count,
      tool_call_count = agg.tool_call_count,
      tool_names = agg.tool_names,
      models = agg.models,
      usage_record_count = agg.usage_record_count,
      started_at = agg.started_at,
      ended_at = agg.ended_at,
      revision = s.revision + 1,
      dirty = false,
      updated_at = now()
    FROM (
      SELECT d.id,
        (SELECT count(*) FROM records r WHERE r.tenant_id = d.tenant_id AND r.session_pk = d.id
           AND r.role IN ('user', 'assistant')) AS message_count,
        (SELECT count(*) FROM records r WHERE r.tenant_id = d.tenant_id AND r.session_pk = d.id
           AND r.role = 'tool_call') AS tool_call_count,
        (SELECT coalesce(jsonb_agg(DISTINCT r.tool_name ORDER BY r.tool_name), '[]'::jsonb)
           FROM records r WHERE r.tenant_id = d.tenant_id AND r.session_pk = d.id
           AND r.tool_name IS NOT NULL) AS tool_names,
        (SELECT coalesce(jsonb_agg(DISTINCT m.model ORDER BY m.model), '[]'::jsonb) FROM (
           SELECT r.model FROM records r WHERE r.tenant_id = d.tenant_id AND r.session_pk = d.id
             AND r.model IS NOT NULL
           UNION SELECT u.model FROM usage_records u WHERE u.tenant_id = d.tenant_id
             AND u.session_pk = d.id AND u.model <> 'unknown') m) AS models,
        (SELECT count(*) FROM usage_records u WHERE u.tenant_id = d.tenant_id
           AND u.session_pk = d.id) AS usage_record_count,
        (SELECT min(t) FROM (
           SELECT min(r.occurred_at) t FROM records r WHERE r.tenant_id = d.tenant_id
             AND r.session_pk = d.id
           UNION ALL SELECT min(u.occurred_at) FROM usage_records u
             WHERE u.tenant_id = d.tenant_id AND u.session_pk = d.id) x) AS started_at,
        (SELECT max(t) FROM (
           SELECT max(r.occurred_at) t FROM records r WHERE r.tenant_id = d.tenant_id
             AND r.session_pk = d.id
           UNION ALL SELECT max(u.occurred_at) FROM usage_records u
             WHERE u.tenant_id = d.tenant_id AND u.session_pk = d.id) x) AS ended_at
      FROM sessions d WHERE d.tenant_id = :tenant AND d.dirty
      ORDER BY d.id
      FOR UPDATE
    ) AS agg
    WHERE s.id = agg.id AND s.tenant_id = :tenant
    RETURNING s.id, s.kind, s.session_id, s.project_key, s.revision, s.started_at, s.ended_at,
      s.created_at, s.message_count, s.usage_record_count, s.models
    """
)


async def flush_sessions(conn: AsyncConnection, tenant_id: UUID, *, correlation_id: str) -> int:
    """Refresh aggregates of changed sessions and publish a session.imported revision each."""
    rows = (await conn.execute(_REFRESH, {"tenant": tenant_id})).all()
    if not rows:
        return 0
    keys = sorted({row.project_key for row in rows if row.project_key})
    project_rows: dict[str, Any] = {}
    if keys:
        project_rows = {
            row.project_key: row
            for row in await conn.execute(
                select(
                    projects.c.project_key,
                    projects.c.alias,
                    projects.c.repository,
                    projects.c.display_name,
                ).where(
                    projects.c.tenant_id == tenant_id,
                    projects.c.project_key.in_(keys),
                )
            )
        }
    for row in rows:
        label = None
        if row.project_key:
            proj = project_rows.get(row.project_key)
            label = project_meta.effective_label(
                row.project_key,
                alias=proj.alias if proj is not None else None,
                repository=proj.repository if proj is not None else None,
                display_name=proj.display_name if proj is not None else None,
            )
        await enqueue(
            conn,
            event_outbox,
            EventEnvelope.new(
                "session.imported.v1",
                producer=MODULE_ID,
                tenant_id=tenant_id,
                correlation_id=correlation_id,
                event_id=identity.session_event_id(tenant_id, row.id, row.revision),
                data={
                    "session_id": row.session_id,
                    "source": row.kind,
                    "revision": row.revision,
                    "project_label": label,
                    "started_at": iso(row.started_at or row.created_at),
                    "ended_at": iso(row.ended_at) if row.ended_at else None,
                    "message_count": row.message_count,
                    "usage_record_count": row.usage_record_count,
                    "models": list(row.models),
                },
            ),
        )
    return len(rows)
