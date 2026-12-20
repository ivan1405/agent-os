"""Persistence for credential-bearing sources. Only public fields are serialized."""

from datetime import datetime, timedelta
from typing import Any, get_args
from uuid import UUID

from sqlalchemy import delete, func, insert, or_, select, update
from sqlalchemy.engine import Row
from sqlalchemy.ext.asyncio import AsyncConnection

from agentos_ingestion.adapters.tables import remote_connections as connections
from agentos_ingestion.adapters.tables import sources
from agentos_ingestion.domain.records import RemoteKind

REMOTE_KINDS = get_args(RemoteKind)
type ResultRow = Row[*tuple[Any, ...]]
_JOIN = sources.join(connections)
_PUBLIC = (
    sources.c.id,
    sources.c.kind,
    sources.c.name,
    sources.c.created_at,
    connections.c.organization,
    connections.c.last_sync_at,
    connections.c.failure,
    connections.c.inventory,
    connections.c.settings,
)
PENDING = "pending"


def signed_in(settings: dict[str, str] | None) -> bool:
    return (settings or {}).get("auth") == "oauth"


def view(row: ResultRow) -> dict[str, Any]:
    settings = row.settings or {}
    return {
        "id": str(row.id),
        "kind": row.kind,
        "name": row.name,
        "organization": row.organization,
        "created_at": row.created_at.isoformat(),
        "last_sync_at": row.last_sync_at.isoformat() if row.last_sync_at else None,
        "failure": row.failure,
        "agents": row.inventory or [],
        "sign_in": signed_in(settings),
        "account": settings.get("account"),
        "needs_scope": PENDING in settings,
    }


async def add(
    conn: AsyncConnection,
    tenant: UUID,
    source: UUID,
    organization: str | None,
    credential: bytes,
    settings: dict[str, str],
) -> dict[str, Any]:
    await conn.execute(
        insert(connections).values(
            tenant_id=tenant,
            source_id=source,
            organization=organization,
            credential=credential,
            settings=settings,
        )
    )
    row = (
        await conn.execute(
            select(*_PUBLIC)
            .select_from(_JOIN)
            .where(sources.c.tenant_id == tenant, sources.c.id == source)
        )
    ).one()
    return view(row)


async def get(conn: AsyncConnection, tenant: UUID, owner: str, source: UUID) -> ResultRow | None:
    """A connection of the owner, with its sealed credential, locked for update."""
    return (
        await conn.execute(
            select(*_PUBLIC, connections.c.credential)
            .select_from(_JOIN)
            .where(
                sources.c.tenant_id == tenant,
                sources.c.id == source,
                sources.c.created_by == owner,
            )
            .with_for_update(of=connections)
        )
    ).first()


async def view_one(conn: AsyncConnection, tenant: UUID, source: UUID) -> dict[str, Any]:
    row = (
        await conn.execute(
            select(*_PUBLIC)
            .select_from(_JOIN)
            .where(sources.c.tenant_id == tenant, sources.c.id == source)
        )
    ).one()
    return view(row)


async def update_connection(
    conn: AsyncConnection, tenant: UUID, source: UUID, **changes: Any
) -> None:
    await conn.execute(
        update(connections)
        .where(connections.c.tenant_id == tenant, connections.c.source_id == source)
        .values(**changes)
    )


async def rename(conn: AsyncConnection, tenant: UUID, source: UUID, name: str) -> None:
    await conn.execute(
        update(sources)
        .where(sources.c.tenant_id == tenant, sources.c.id == source)
        .values(name=name)
    )


async def taken_names(conn: AsyncConnection, tenant: UUID, prefix: str) -> set[str]:
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    rows = await conn.execute(
        select(sources.c.name).where(
            sources.c.tenant_id == tenant, sources.c.name.like(f"{escaped}%", escape="\\")
        )
    )
    return {name for (name,) in rows.all()}


async def list_connections(
    conn: AsyncConnection, tenant: UUID, owner: str, after: UUID | None = None, *, limit: int = 50
) -> list[ResultRow]:
    stmt = (
        select(*_PUBLIC)
        .select_from(_JOIN)
        .where(sources.c.tenant_id == tenant, sources.c.created_by == owner)
    )
    if after is not None:
        stmt = stmt.where(sources.c.id > after)
    return list((await conn.execute(stmt.order_by(sources.c.id).limit(limit))).all())


async def remove(conn: AsyncConnection, tenant: UUID, owner: str, source: UUID) -> bool:
    result = await conn.execute(
        delete(sources).where(
            sources.c.tenant_id == tenant,
            sources.c.id == source,
            sources.c.created_by == owner,
            sources.c.kind.in_(REMOTE_KINDS),
        )
    )
    return result.rowcount == 1


async def claim(conn: AsyncConnection, now: datetime) -> tuple[ResultRow, datetime] | None:
    row = (
        await conn.execute(
            select(*connections.c, sources.c.kind)
            .select_from(_JOIN)
            .where(
                sources.c.enabled.is_(True),
                connections.c.next_sync_at <= now,
                or_(connections.c.settings.is_(None), ~connections.c.settings.has_key(PENDING)),
            )
            .order_by(connections.c.next_sync_at, connections.c.source_id)
            .limit(1)
            .with_for_update(of=connections, skip_locked=True)
        )
    ).first()
    if row is None:
        return None
    lease = now + timedelta(minutes=5)
    await conn.execute(
        update(connections)
        .where(connections.c.tenant_id == row.tenant_id, connections.c.source_id == row.source_id)
        .values(next_sync_at=lease)
    )
    return row, lease


async def finish(
    conn: AsyncConnection,
    tenant: UUID,
    source: UUID,
    lease: datetime,
    failure: str | None,
    inventory: list[dict[str, str | None]] | None,
    credential: bytes | None = None,
) -> None:
    changes: dict[str, Any] = {
        "failure": failure,
        "next_sync_at": func.now() + timedelta(hours=1 if failure else 6),
    }
    if credential is not None:
        changes["credential"] = credential
    if inventory is not None:
        changes.update(inventory=inventory, last_sync_at=func.now())
    await conn.execute(
        update(connections)
        .where(
            connections.c.tenant_id == tenant,
            connections.c.source_id == source,
            connections.c.next_sync_at == lease,
        )
        .values(**changes)
    )
