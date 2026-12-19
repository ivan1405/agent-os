from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import delete, func, or_, select, text, tuple_, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from agentos_identity.adapters.tables import (
    approval_requirements,
    memberships,
    refresh_tokens,
    sessions,
    tenants,
    users,
)
from agentos_identity.domain.models import (
    Member,
    Membership,
    RefreshToken,
    Role,
    Session,
    TenantSummary,
    User,
)


def _user(row: Any) -> User:
    return User(
        id=row.id,
        email=row.email,
        name=row.name,
        platform_operator=row.platform_operator,
        password_hash=row.password_hash,
        disabled=row.disabled,
    )


def _session(row: Any) -> Session:
    return Session(
        id=row.id,
        user_id=row.user_id,
        tenant_id=row.tenant_id,
        expires_at=row.expires_at,
        revoked_at=row.revoked_at,
    )


def _member(row: Any) -> Member:
    return Member(
        user_id=row.user_id,
        email=row.email,
        name=row.name,
        role=cast(Role, row.role),
        joined_at=row.created_at,
    )


class IdentityTx:
    """Queries for one transaction. Tenant-scoped queries always take the tenant id."""

    def __init__(self, conn: AsyncConnection) -> None:
        self._conn = conn

    async def user_by_email(self, email: str) -> User | None:
        row = (await self._conn.execute(select(users).where(users.c.email == email))).first()
        return _user(row) if row else None

    async def user(self, user_id: UUID) -> User | None:
        row = (await self._conn.execute(select(users).where(users.c.id == user_id))).first()
        return _user(row) if row else None

    async def set_password_hash(self, user_id: UUID, password_hash: str, now: datetime) -> None:
        await self._conn.execute(
            update(users)
            .where(users.c.id == user_id)
            .values(password_hash=password_hash, updated_at=now)
        )

    async def memberships(self, user_id: UUID) -> list[Membership]:
        rows = await self._conn.execute(
            select(memberships.c.tenant_id, memberships.c.role, tenants.c.slug, tenants.c.name)
            .join(tenants, tenants.c.id == memberships.c.tenant_id)
            .where(memberships.c.user_id == user_id)
            .order_by(tenants.c.slug)
        )
        return [
            Membership(
                tenant_id=row.tenant_id,
                tenant_slug=row.slug,
                tenant_name=row.name,
                role=cast(Role, row.role),
            )
            for row in rows
        ]

    async def create_session(self, session: Session, now: datetime) -> None:
        await self._conn.execute(
            sessions.insert().values(
                id=session.id,
                user_id=session.user_id,
                tenant_id=session.tenant_id,
                created_at=now,
                last_used_at=now,
                expires_at=session.expires_at,
            )
        )

    async def add_refresh_token(
        self, *, token_id: UUID, session_id: UUID, token_hash: str, now: datetime
    ) -> None:
        await self._conn.execute(
            refresh_tokens.insert().values(
                id=token_id, session_id=session_id, token_hash=token_hash, created_at=now
            )
        )

    async def refresh_token_for_update(self, token_hash: str) -> RefreshToken | None:
        row = (
            await self._conn.execute(
                select(
                    refresh_tokens.c.id.label("token_id"),
                    refresh_tokens.c.used_at,
                    sessions,
                )
                .join(sessions, sessions.c.id == refresh_tokens.c.session_id)
                .where(refresh_tokens.c.token_hash == token_hash)
                .with_for_update()
            )
        ).first()
        if row is None:
            return None
        return RefreshToken(id=row.token_id, session=_session(row), used_at=row.used_at)

    async def mark_refresh_used(self, token_id: UUID, now: datetime) -> None:
        await self._conn.execute(
            update(refresh_tokens).where(refresh_tokens.c.id == token_id).values(used_at=now)
        )

    async def session_for_update(self, session_id: UUID) -> Session | None:
        row = (
            await self._conn.execute(
                select(sessions).where(sessions.c.id == session_id).with_for_update()
            )
        ).first()
        return _session(row) if row else None

    async def revoke_session(self, session_id: UUID, now: datetime, reason: str) -> bool:
        result = await self._conn.execute(
            update(sessions)
            .where(sessions.c.id == session_id, sessions.c.revoked_at.is_(None))
            .values(revoked_at=now, revoked_reason=reason)
            .returning(sessions.c.id)
        )
        return result.first() is not None

    async def set_session_tenant(
        self, session_id: UUID, tenant_id: UUID | None, now: datetime
    ) -> None:
        await self._conn.execute(
            update(sessions)
            .where(sessions.c.id == session_id)
            .values(tenant_id=tenant_id, last_used_at=now)
        )

    async def members(
        self, tenant_id: UUID, after: tuple[str, UUID] | None, limit: int
    ) -> list[Member]:
        query = (
            select(
                memberships.c.user_id,
                memberships.c.role,
                memberships.c.created_at,
                users.c.email,
                users.c.name,
            )
            .join(users, users.c.id == memberships.c.user_id)
            .where(memberships.c.tenant_id == tenant_id)
            .order_by(users.c.email, users.c.id)
            .limit(limit)
        )
        if after is not None:
            query = query.where(tuple_(users.c.email, users.c.id) > tuple_(*after))
        return [_member(row) for row in await self._conn.execute(query)]

    async def member_for_update(self, tenant_id: UUID, user_id: UUID) -> Member | None:
        row = (
            await self._conn.execute(
                select(
                    memberships.c.user_id,
                    memberships.c.role,
                    memberships.c.created_at,
                    users.c.email,
                    users.c.name,
                )
                .join(users, users.c.id == memberships.c.user_id)
                .where(memberships.c.tenant_id == tenant_id, memberships.c.user_id == user_id)
                .with_for_update(of=memberships)
            )
        ).first()
        return _member(row) if row else None

    async def other_admins(self, tenant_id: UUID, user_id: UUID) -> int:
        """Locks the tenant's admin memberships so concurrent demotions serialize."""
        rows = await self._conn.execute(
            select(memberships.c.user_id)
            .where(memberships.c.tenant_id == tenant_id, memberships.c.role == "admin")
            .with_for_update()
        )
        return sum(1 for row in rows if row.user_id != user_id)

    async def set_role(self, tenant_id: UUID, user_id: UUID, role: Role) -> None:
        await self._conn.execute(
            update(memberships)
            .where(memberships.c.tenant_id == tenant_id, memberships.c.user_id == user_id)
            .values(role=role)
        )

    async def tenants(self, after_slug: str | None, limit: int) -> list[TenantSummary]:
        member_count = (
            select(func.count())
            .select_from(memberships)
            .where(memberships.c.tenant_id == tenants.c.id)
            .scalar_subquery()
        )
        query = (
            select(tenants, member_count.label("member_count"))
            .order_by(tenants.c.slug)
            .limit(limit)
        )
        if after_slug is not None:
            query = query.where(tenants.c.slug > after_slug)
        return [
            TenantSummary(
                id=row.id,
                slug=row.slug,
                name=row.name,
                member_count=row.member_count,
                created_at=row.created_at,
            )
            for row in await self._conn.execute(query)
        ]

    async def upsert_tenant(self, tenant_id: UUID, slug: str, name: str) -> None:
        await self._conn.execute(
            insert(tenants).values(id=tenant_id, slug=slug, name=name).on_conflict_do_nothing()
        )

    async def insert_user_if_missing(
        self,
        *,
        user_id: UUID,
        email: str,
        name: str,
        password_hash: str,
        platform_operator: bool,
    ) -> bool:
        result = await self._conn.execute(
            insert(users)
            .values(
                id=user_id,
                email=email,
                name=name,
                password_hash=password_hash,
                platform_operator=platform_operator,
            )
            .on_conflict_do_nothing()
            .returning(users.c.id)
        )
        return result.first() is not None

    async def existing_user_ids(self, user_ids: Sequence[UUID], emails: Sequence[str]) -> set[UUID]:
        rows = await self._conn.execute(
            select(users.c.id).where(or_(users.c.id.in_(user_ids), users.c.email.in_(emails)))
        )
        return {row.id for row in rows}

    async def add_membership_if_missing(self, tenant_id: UUID, user_id: UUID, role: Role) -> bool:
        result = await self._conn.execute(
            insert(memberships)
            .values(tenant_id=tenant_id, user_id=user_id, role=role)
            .on_conflict_do_nothing()
            .returning(memberships.c.user_id)
        )
        return result.first() is not None

    async def remove_membership_if_present(self, tenant_id: UUID, user_id: UUID) -> bool:
        result = await self._conn.execute(
            delete(memberships)
            .where(memberships.c.tenant_id == tenant_id, memberships.c.user_id == user_id)
            .returning(memberships.c.user_id)
        )
        return result.first() is not None

    async def tenant_exists(self, tenant_id: UUID) -> bool:
        query = select(tenants.c.id).where(tenants.c.id == tenant_id)
        return (await self._conn.execute(query)).first() is not None

    async def approval_requirements(self, tenant_id: UUID) -> list[str]:
        row = (
            await self._conn.execute(
                select(approval_requirements.c.required_actions).where(
                    approval_requirements.c.tenant_id == tenant_id
                )
            )
        ).first()
        return list(row.required_actions) if row else []

    async def set_approval_requirements(
        self, tenant_id: UUID, actions: Sequence[str], user_id: UUID, now: datetime
    ) -> None:
        statement = insert(approval_requirements).values(
            tenant_id=tenant_id, required_actions=list(actions), updated_at=now, updated_by=user_id
        )
        await self._conn.execute(
            statement.on_conflict_do_update(
                index_elements=[approval_requirements.c.tenant_id],
                set_={
                    "required_actions": statement.excluded.required_actions,
                    "updated_at": statement.excluded.updated_at,
                    "updated_by": statement.excluded.updated_by,
                },
            )
        )


class IdentityStore:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[IdentityTx]:
        async with self.engine.begin() as conn:
            yield IdentityTx(conn)

    async def ping(self) -> None:
        async with self.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))
