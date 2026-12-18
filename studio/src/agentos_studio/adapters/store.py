from collections.abc import Callable
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import delete, func, insert, select, update
from sqlalchemy.engine import Row
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from agentos_studio.adapters.tables import drafts, publications
from agentos_studio.application.ports import (
    DraftNotFound,
    PreconditionFailed,
    PublishedVersion,
    VersionNotFound,
)

Change = Callable[[dict[str, Any]], dict[str, Any]]
# (content, draft revision) -> (registry version body, registry agent registration body)
Prepare = Callable[[dict[str, Any], int], tuple[dict[str, Any], dict[str, Any]]]


class DraftStore:
    """Every query is scoped by tenant; a draft of another tenant does not exist."""

    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    async def ping(self) -> None:
        async with self.engine.connect() as conn:
            await conn.execute(select(1))

    async def create(
        self, tenant_id: UUID, user_id: UUID, content: dict[str, Any], now: datetime
    ) -> Row[Any]:
        async with self.engine.begin() as conn:
            return (
                await conn.execute(
                    insert(drafts)
                    .values(
                        id=uuid4(),
                        tenant_id=tenant_id,
                        created_by=user_id,
                        updated_by=user_id,
                        revision=1,
                        content=content,
                        created_at=now,
                        updated_at=now,
                    )
                    .returning(drafts)
                )
            ).one()

    async def get(self, tenant_id: UUID, draft_id: UUID) -> Row[Any] | None:
        async with self.engine.connect() as conn:
            return (
                await conn.execute(
                    select(drafts).where(drafts.c.tenant_id == tenant_id, drafts.c.id == draft_id)
                )
            ).first()

    async def page(self, tenant_id: UUID, before: int | None, limit: int) -> list[Row[Any]]:
        query = select(drafts).where(drafts.c.tenant_id == tenant_id)
        if before is not None:
            query = query.where(drafts.c.seq < before)
        async with self.engine.connect() as conn:
            return list(
                (await conn.execute(query.order_by(drafts.c.seq.desc()).limit(limit))).all()
            )

    async def update(
        self,
        tenant_id: UUID,
        draft_id: UUID,
        user_id: UUID,
        expected: frozenset[int] | None,
        change: Change,
        now: datetime,
    ) -> Row[Any]:
        async with self.engine.begin() as conn:
            row = await self._lock(conn, tenant_id, draft_id)
            if expected is not None and row.revision not in expected:
                raise PreconditionFailed(row.revision)
            content = change(dict(row.content))
            return (
                await conn.execute(
                    update(drafts)
                    .where(drafts.c.id == row.id)
                    .values(
                        content=content,
                        revision=row.revision + 1,
                        updated_by=user_id,
                        updated_at=now,
                    )
                    .returning(drafts)
                )
            ).one()

    async def start_publication(
        self,
        *,
        tenant_id: UUID,
        draft_id: UUID,
        key: str,
        kind: str,
        fingerprint: str,
        expected: frozenset[int] | None,
        revert_to: int | None,
        actor_id: UUID,
        registry_key: str,
        now: datetime,
        prepare: Prepare,
    ) -> Row[Any]:
        """The publication for this idempotency key: the existing one, or a new pending one.

        The draft row stays locked for the whole transaction, so requests on one draft are
        serialized and a key is recorded once. A revert first restores the stored content of
        the earlier version as a new draft revision."""
        async with self.engine.begin() as conn:
            draft = await self._lock(conn, tenant_id, draft_id)
            existing = (
                await conn.execute(
                    select(publications).where(
                        publications.c.tenant_id == tenant_id,
                        publications.c.draft_id == draft_id,
                        publications.c.idempotency_key == key,
                    )
                )
            ).first()
            if existing is not None:
                return existing
            if expected is not None and draft.revision not in expected:
                raise PreconditionFailed(draft.revision)
            content, revision = dict(draft.content), draft.revision
            if revert_to is not None:
                source = (
                    await conn.execute(
                        select(publications.c.content).where(
                            publications.c.tenant_id == tenant_id,
                            publications.c.draft_id == draft_id,
                            publications.c.version == revert_to,
                            publications.c.state == "published",
                        )
                    )
                ).first()
                if source is None:
                    raise VersionNotFound()
                content, revision = dict(source.content), draft.revision + 1
            body, registration = prepare(content, revision)
            changes: dict[str, Any] = {}
            if revert_to is not None:
                changes.update(content=content, revision=revision, updated_by=actor_id)
                changes["updated_at"] = now
            if draft.agent_id is None and draft.registration is None:
                changes["registration"] = registration
            if changes:
                await conn.execute(update(drafts).where(drafts.c.id == draft_id).values(**changes))
            return (
                await conn.execute(
                    insert(publications)
                    .values(
                        id=uuid4(),
                        tenant_id=tenant_id,
                        draft_id=draft_id,
                        idempotency_key=key,
                        kind=kind,
                        fingerprint=fingerprint,
                        state="pending",
                        draft_revision=revision,
                        reverted_from=revert_to,
                        content=content,
                        registry_key=registry_key,
                        registry_body=body,
                        published_by=actor_id,
                        created_at=now,
                    )
                    .returning(publications)
                )
            ).one()

    async def set_agent(self, tenant_id: UUID, draft_id: UUID, agent_id: UUID) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                update(drafts)
                .where(
                    drafts.c.tenant_id == tenant_id,
                    drafts.c.id == draft_id,
                    drafts.c.agent_id.is_(None),
                )
                .values(agent_id=agent_id)
            )

    async def complete(
        self, publication_id: UUID, version: PublishedVersion
    ) -> tuple[Row[Any], bool] | None:
        """Mark the publication published; False when a concurrent request with the same key
        already did. None when the attempt was discarded meanwhile."""
        async with self.engine.begin() as conn:
            row = (
                await conn.execute(
                    update(publications)
                    .where(publications.c.id == publication_id, publications.c.state == "pending")
                    .values(
                        state="published",
                        agent_id=version.agent_id,
                        version=version.version,
                        digest=version.digest,
                        published_at=version.published_at,
                    )
                    .returning(publications)
                )
            ).first()
            if row is None:
                existing = (
                    await conn.execute(
                        select(publications).where(
                            publications.c.id == publication_id,
                            publications.c.state == "published",
                        )
                    )
                ).first()
                return None if existing is None else (existing, False)
            await conn.execute(
                update(drafts)
                .where(drafts.c.id == row.draft_id)
                .values(
                    agent_id=func.coalesce(drafts.c.agent_id, version.agent_id),
                    latest_version=func.greatest(
                        func.coalesce(drafts.c.latest_version, 0), version.version
                    ),
                )
            )
            return row, True

    async def discard(self, publication_id: UUID) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(
                delete(publications).where(
                    publications.c.id == publication_id, publications.c.state == "pending"
                )
            )

    async def versions(
        self, tenant_id: UUID, draft_id: UUID, before: int | None, limit: int
    ) -> list[Row[Any]]:
        query = select(publications).where(
            publications.c.tenant_id == tenant_id,
            publications.c.draft_id == draft_id,
            publications.c.state == "published",
        )
        if before is not None:
            query = query.where(publications.c.version < before)
        async with self.engine.connect() as conn:
            return list(
                (
                    await conn.execute(query.order_by(publications.c.version.desc()).limit(limit))
                ).all()
            )

    async def _lock(self, conn: AsyncConnection, tenant_id: UUID, draft_id: UUID) -> Row[Any]:
        row = (
            await conn.execute(
                select(drafts)
                .where(drafts.c.tenant_id == tenant_id, drafts.c.id == draft_id)
                .with_for_update()
            )
        ).first()
        if row is None:
            raise DraftNotFound()
        return row
