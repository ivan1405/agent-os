"""SQLAlchemy Core implementation of the marketplace ports. Every statement filters by tenant."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from agentos_messaging import EventEnvelope
from agentos_messaging.outbox import claim
from sqlalchemy import Text, and_, cast, delete, func, insert, literal, or_, select, tuple_, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Row
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from sqlalchemy.sql.elements import ColumnElement

from agentos_marketplace.adapters.tables import agent_projections as agents
from agentos_marketplace.adapters.tables import (
    event_inbox,
    listing_comments,
    listing_members,
    listings,
)
from agentos_marketplace.application.ports import ListingFilters, Repository
from agentos_marketplace.domain.model import (
    LAUNCHABLE,
    Actor,
    AgentProjection,
    Category,
    Listing,
    ListingStatus,
    WithdrawalReason,
)
from agentos_marketplace.domain.social import Comment, Engagement

_PROJECTION_COLUMNS = (
    "kind",
    "name",
    "description",
    "owner_id",
    "team",
    "tags",
    "capabilities",
    "provider",
    "protocol",
    "endpoint_url",
    "visibility",
    "lifecycle",
    "untrusted_fields",
    "revision",
    "latest_version",
    "grants",
    "versions",
)


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _projection(row: Row[Any], prefix: str = "") -> AgentProjection:
    def value(name: str) -> Any:
        return getattr(row, f"{prefix}{name}")

    return AgentProjection(
        tenant_id=value("tenant_id"),
        agent_id=value("agent_id"),
        **{name: value(name) for name in _PROJECTION_COLUMNS},
    )


def _listing(row: Row[Any], prefix: str = "") -> Listing:
    def value(name: str) -> Any:
        return getattr(row, f"{prefix}{name}")

    return Listing(
        id=value("id"),
        tenant_id=value("tenant_id"),
        agent_id=value("agent_id"),
        status=ListingStatus(value("status")),
        category=Category(value("category")),
        version=value("version"),
        published_by=value("published_by"),
        published_at=value("published_at"),
        updated_at=value("updated_at"),
        withdrawn_by=value("withdrawn_by"),
        withdrawn_at=value("withdrawn_at"),
        withdrawal_reason=WithdrawalReason(reason)
        if (reason := value("withdrawal_reason"))
        else None,
    )


def viewable_by(actor: Actor) -> ColumnElement[bool]:
    """SQL form of domain.visibility.can_view over the projection."""
    if actor.role == "admin":
        return literal(True)
    user = str(actor.user_id)
    return or_(
        agents.c.visibility == "tenant",
        agents.c.owner_id == actor.user_id,
        agents.c.grants.contains([{"user_id": user, "permission": "manage"}]),
        and_(agents.c.visibility == "restricted", agents.c.grants.contains([{"user_id": user}])),
    )


def _offered_version_published() -> ColumnElement[bool]:
    pinned = agents.c.versions.contains(
        func.jsonb_build_array(
            func.jsonb_build_object("version", listings.c.version, "status", "published")
        )
    )
    return or_(
        and_(listings.c.version.is_(None), agents.c.latest_version.is_not(None)),
        and_(listings.c.version.is_not(None), pinned),
    )


def _listing_columns() -> list[Any]:
    return [column.label(f"l_{column.name}") for column in listings.c]


def _agent_columns() -> list[Any]:
    return [column.label(f"a_{column.name}") for column in agents.c]


class SqlRepository(Repository):
    def __init__(self, conn: AsyncConnection) -> None:
        self._conn = conn

    async def upsert_projection(self, agent: AgentProjection) -> bool:
        values = {name: getattr(agent, name) for name in _PROJECTION_COLUMNS}
        statement = (
            pg_insert(agents)
            .values(tenant_id=agent.tenant_id, agent_id=agent.agent_id, **values)
            .on_conflict_do_update(
                index_elements=["tenant_id", "agent_id"],
                set_={**values, "synced_at": func.now()},
                where=agents.c.revision < agent.revision,
            )
            .returning(agents.c.agent_id)
        )
        return (await self._conn.execute(statement)).first() is not None

    async def get_projection(self, tenant_id: UUID, agent_id: UUID) -> AgentProjection | None:
        row = (
            await self._conn.execute(
                select(agents).where(agents.c.tenant_id == tenant_id, agents.c.agent_id == agent_id)
            )
        ).first()
        return _projection(row) if row else None

    async def list_viewable(
        self, actor: Actor, q: str | None, after: tuple[str, UUID] | None, limit: int
    ) -> list[tuple[AgentProjection, Listing | None]]:
        name_key = func.lower(agents.c.name)
        conditions: list[ColumnElement[bool]] = [
            agents.c.tenant_id == actor.tenant_id,
            agents.c.kind != "assistant",
            viewable_by(actor),
        ]
        if q:
            pattern = _like(q)
            conditions.append(
                or_(
                    agents.c.name.ilike(pattern, escape="\\"),
                    cast(agents.c.capabilities, Text).ilike(pattern, escape="\\"),
                )
            )
        if after is not None:
            conditions.append(
                or_(name_key > after[0], and_(name_key == after[0], agents.c.agent_id > after[1]))
            )
        query = (
            select(*_agent_columns(), *_listing_columns())
            .select_from(
                agents.outerjoin(
                    listings,
                    and_(
                        listings.c.tenant_id == agents.c.tenant_id,
                        listings.c.agent_id == agents.c.agent_id,
                    ),
                )
            )
            .where(*conditions)
            .order_by(name_key, agents.c.agent_id)
            .limit(limit)
        )
        rows = await self._conn.execute(query)
        return [
            (_projection(row, "a_"), _listing(row, "l_") if row.l_id is not None else None)
            for row in rows
        ]

    async def search_listings(
        self, actor: Actor, filters: ListingFilters, after: tuple[str, UUID] | None, limit: int
    ) -> list[tuple[Listing, AgentProjection]]:
        return await self._browse_listings(actor, filters, after, limit, latest=False)

    async def feed_listings(
        self, actor: Actor, filters: ListingFilters, after: tuple[datetime, UUID] | None, limit: int
    ) -> list[tuple[Listing, AgentProjection]]:
        return await self._browse_listings(actor, filters, after, limit, latest=True)

    async def _browse_listings(
        self,
        actor: Actor,
        filters: ListingFilters,
        after: tuple[str | datetime, UUID] | None,
        limit: int,
        *,
        latest: bool,
    ) -> list[tuple[Listing, AgentProjection]]:
        key = listings.c.published_at if latest else func.lower(agents.c.name)
        conditions: list[ColumnElement[bool]] = [
            listings.c.tenant_id == actor.tenant_id,
            listings.c.status == ListingStatus.PUBLISHED.value,
            agents.c.lifecycle.in_(sorted(LAUNCHABLE)),
            agents.c.kind != "assistant",
            viewable_by(actor),
            _offered_version_published(),
        ]
        if filters.q:
            pattern = _like(filters.q)
            conditions.append(
                or_(
                    agents.c.name.ilike(pattern, escape="\\"),
                    agents.c.description.ilike(pattern, escape="\\"),
                    cast(agents.c.capabilities, Text).ilike(pattern, escape="\\"),
                )
            )
        if filters.team:
            conditions.append(func.lower(agents.c.team) == filters.team.lower())
        if filters.provider:
            conditions.append(func.lower(agents.c.provider) == filters.provider.lower())
        if filters.category:
            conditions.append(listings.c.category == filters.category.value)
        if filters.kind:
            conditions.append(agents.c.kind == filters.kind)
        if after is not None:
            position = tuple_(key, listings.c.id)
            conditions.append(position < after if latest else position > after)
        query = (
            select(*_listing_columns(), *_agent_columns())
            .select_from(
                listings.join(
                    agents,
                    and_(
                        agents.c.tenant_id == listings.c.tenant_id,
                        agents.c.agent_id == listings.c.agent_id,
                    ),
                )
            )
            .where(*conditions)
            .order_by(*((key.desc(), listings.c.id.desc()) if latest else (key, listings.c.id)))
        )
        rows = await self._conn.execute(query.limit(limit))
        return [(_listing(row, "l_"), _projection(row, "a_")) for row in rows]

    async def engagement(self, actor: Actor, listing_ids: list[UUID]) -> dict[UUID, Engagement]:
        members = listing_members.c
        comments = listing_comments.c
        subject = (members.tenant_id == listings.c.tenant_id, members.listing_id == listings.c.id)
        likes = (*subject, members.kind == "like")
        counts = select(
            listings.c.id,
            select(func.count()).where(*likes).scalar_subquery(),
            select(func.count())
            .where(comments.tenant_id == listings.c.tenant_id, comments.listing_id == listings.c.id)
            .scalar_subquery(),
            select(func.count()).where(*subject, members.kind == "adoption").scalar_subquery(),
            select(members.user_id).where(*likes, members.user_id == actor.user_id).exists(),
        ).where(listings.c.tenant_id == actor.tenant_id, listings.c.id.in_(listing_ids))
        rows = await self._conn.execute(counts)
        return {
            listing_id: Engagement(likes_count, comments_count, adopters, liked)
            for listing_id, likes_count, comments_count, adopters, liked in rows
        }

    async def set_engagement(
        self, actor: Actor, listing_id: UUID, kind: Literal["like", "adoption"], enabled: bool
    ) -> None:
        members = listing_members.c
        if enabled:
            statement = (
                pg_insert(listing_members)
                .values(
                    tenant_id=actor.tenant_id,
                    listing_id=listing_id,
                    kind=kind,
                    user_id=actor.user_id,
                )
                .on_conflict_do_nothing()
            )
            await self._conn.execute(statement)
        else:
            await self._conn.execute(
                delete(listing_members).where(
                    members.tenant_id == actor.tenant_id,
                    members.listing_id == listing_id,
                    members.kind == kind,
                    members.user_id == actor.user_id,
                )
            )

    async def list_comments(
        self, tenant_id: UUID, listing_id: UUID, after: tuple[datetime, UUID] | None, limit: int
    ) -> list[Comment]:
        c = listing_comments.c
        query = select(c.id, c.author_id, c.body, c.created_at).where(
            c.tenant_id == tenant_id, c.listing_id == listing_id
        )
        if after is not None:
            query = query.where(tuple_(c.created_at, c.id) < after)
        rows = await self._conn.execute(
            query.order_by(c.created_at.desc(), c.id.desc()).limit(limit)
        )
        return [Comment(row.id, row.author_id, row.body, row.created_at) for row in rows]

    async def insert_comment(self, tenant_id: UUID, listing_id: UUID, comment: Comment) -> None:
        await self._conn.execute(
            insert(listing_comments).values(
                tenant_id=tenant_id,
                listing_id=listing_id,
                id=comment.id,
                author_id=comment.author_id,
                body=comment.body,
                created_at=comment.created_at,
            )
        )

    async def get_listing(
        self, tenant_id: UUID, listing_id: UUID, *, lock: bool = False
    ) -> Listing | None:
        query = select(listings).where(
            listings.c.tenant_id == tenant_id, listings.c.id == listing_id
        )
        if lock:
            query = query.with_for_update()
        row = (await self._conn.execute(query)).first()
        return _listing(row) if row else None

    async def get_listing_for_agent(
        self, tenant_id: UUID, agent_id: UUID, *, lock: bool = False
    ) -> Listing | None:
        query = select(listings).where(
            listings.c.tenant_id == tenant_id, listings.c.agent_id == agent_id
        )
        if lock:
            query = query.with_for_update()
        row = (await self._conn.execute(query)).first()
        return _listing(row) if row else None

    async def insert_listing(self, listing: Listing) -> None:
        await self._conn.execute(insert(listings).values(**self._listing_values(listing)))

    async def save_listing(self, listing: Listing) -> None:
        values = self._listing_values(listing)
        await self._conn.execute(
            update(listings)
            .where(listings.c.tenant_id == listing.tenant_id, listings.c.id == listing.id)
            .values(**values)
        )

    @staticmethod
    def _listing_values(listing: Listing) -> dict[str, Any]:
        return {
            "id": listing.id,
            "tenant_id": listing.tenant_id,
            "agent_id": listing.agent_id,
            "status": listing.status.value,
            "category": listing.category.value,
            "version": listing.version,
            "published_by": listing.published_by,
            "published_at": listing.published_at,
            "updated_at": listing.updated_at,
            "withdrawn_by": listing.withdrawn_by,
            "withdrawn_at": listing.withdrawn_at,
            "withdrawal_reason": listing.withdrawal_reason.value
            if listing.withdrawal_reason
            else None,
        }

    async def claim(self, envelope: EventEnvelope, consumer: str) -> bool:
        return await claim(self._conn, event_inbox, envelope, consumer)


class SqlUnitOfWork:
    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @asynccontextmanager
    async def __call__(self) -> AsyncIterator[Repository]:
        async with self._engine.begin() as conn:
            yield SqlRepository(conn)
