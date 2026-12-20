"""SQLAlchemy Core implementation of the registry ports. Every statement filters by tenant."""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any
from uuid import UUID

from agentos_messaging import EventEnvelope
from agentos_messaging.outbox import enqueue
from agentos_service_kit import current_correlation_id
from sqlalchemy import Text, and_, cast, delete, exists, func, insert, literal, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.engine import Row
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine
from sqlalchemy.sql.elements import ColumnElement

from agentos_registry.adapters.tables import (
    agent_grants,
    agent_versions,
    agents,
    card_imports,
    event_outbox,
    idempotency_keys,
)
from agentos_registry.application.ports import (
    AgentBundle,
    AgentFilters,
    DomainEvent,
    IdempotencyRecord,
    Repository,
)
from agentos_registry.domain.model import (
    Actor,
    Agent,
    AgentKind,
    CardImport,
    Grant,
    GrantPermission,
    ImportStatus,
    Lifecycle,
    Provenance,
    ProvenanceSource,
    Version,
    VersionStatus,
    Visibility,
)

PRODUCER = "registry"


def _like(term: str) -> str:
    escaped = term.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _agent(row: Row[Any]) -> Agent:
    provenance = row.provenance
    return Agent(
        id=row.id,
        tenant_id=row.tenant_id,
        kind=AgentKind(row.kind),
        name=row.name,
        description=row.description,
        owner_id=row.owner_id,
        team=row.team,
        tags=list(row.tags),
        capabilities=list(row.capabilities),
        provider=row.provider,
        protocol=row.protocol,
        endpoint_url=row.endpoint_url,
        visibility=Visibility(row.visibility),
        lifecycle=Lifecycle(row.lifecycle),
        provenance=Provenance(
            source=ProvenanceSource(provenance["source"]),
            registered_by=UUID(provenance["registered_by"]),
            import_id=UUID(provenance["import_id"]) if provenance.get("import_id") else None,
            card_digest=provenance.get("card_digest"),
            untrusted_fields=list(provenance.get("untrusted_fields", [])),
            external_id=provenance.get("external_id"),
        ),
        revision=row.revision,
        latest_version=row.latest_version,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _agent_values(agent: Agent) -> dict[str, Any]:
    return {
        "kind": agent.kind.value,
        "name": agent.name,
        "description": agent.description,
        "owner_id": agent.owner_id,
        "team": agent.team,
        "tags": list(agent.tags),
        "capabilities": list(agent.capabilities),
        "provider": agent.provider,
        "protocol": agent.protocol,
        "endpoint_url": agent.endpoint_url,
        "visibility": agent.visibility.value,
        "lifecycle": agent.lifecycle.value,
        "provenance": {
            "source": agent.provenance.source.value,
            "registered_by": str(agent.provenance.registered_by),
            "import_id": str(agent.provenance.import_id) if agent.provenance.import_id else None,
            "card_digest": agent.provenance.card_digest,
            "untrusted_fields": list(agent.provenance.untrusted_fields),
            "external_id": agent.provenance.external_id,
        },
        "revision": agent.revision,
        "latest_version": agent.latest_version,
        "updated_at": agent.updated_at,
    }


def _version(row: Row[Any]) -> Version:
    return Version(
        tenant_id=row.tenant_id,
        agent_id=row.agent_id,
        version=row.version,
        status=VersionStatus(row.status),
        digest=row.digest,
        source=ProvenanceSource(row.source),
        snapshot=dict(row.snapshot),
        published_by=row.published_by,
        published_at=row.published_at,
        withdrawn_at=row.withdrawn_at,
        withdrawn_by=row.withdrawn_by,
        withdraw_reason=row.withdraw_reason,
        source_ref=row.source_ref,
    )


def _grant(row: Row[Any]) -> Grant:
    return Grant(
        agent_id=row.agent_id,
        user_id=row.user_id,
        permission=GrantPermission(row.permission),
        granted_by=row.granted_by,
        granted_at=row.granted_at,
    )


def _import(row: Row[Any]) -> CardImport:
    return CardImport(
        id=row.id,
        tenant_id=row.tenant_id,
        status=ImportStatus(row.status),
        card_digest=row.card_digest,
        proposal=dict(row.proposal),
        warnings=list(row.warnings),
        created_by=row.created_by,
        created_at=row.created_at,
        decided_by=row.decided_by,
        decided_at=row.decided_at,
        agent_id=row.agent_id,
    )


def visible_to(actor: Actor) -> ColumnElement[bool]:
    """SQL form of domain.access.can_view for list queries."""
    if actor.role == "admin":
        return literal(True)
    grant = exists().where(
        agent_grants.c.tenant_id == agents.c.tenant_id,
        agent_grants.c.agent_id == agents.c.id,
        agent_grants.c.user_id == actor.user_id,
        or_(
            agent_grants.c.permission == GrantPermission.MANAGE.value,
            agents.c.visibility == Visibility.RESTRICTED.value,
        ),
    )
    return or_(
        agents.c.visibility == Visibility.TENANT.value,
        agents.c.owner_id == actor.user_id,
        grant,
    )


class SqlRepository(Repository):
    def __init__(self, conn: AsyncConnection) -> None:
        self._conn = conn

    async def get_agent(
        self, tenant_id: UUID, agent_id: UUID, *, lock: bool = False
    ) -> Agent | None:
        query = select(agents).where(agents.c.tenant_id == tenant_id, agents.c.id == agent_id)
        if lock:
            query = query.with_for_update()
        row = (await self._conn.execute(query)).first()
        return _agent(row) if row else None

    async def list_agents(
        self,
        actor: Actor,
        filters: AgentFilters,
        after: tuple[datetime, UUID] | None,
        limit: int,
    ) -> list[Agent]:
        conditions: list[ColumnElement[bool]] = [
            agents.c.tenant_id == actor.tenant_id,
            visible_to(actor),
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
        if filters.kind:
            conditions.append(agents.c.kind == filters.kind.value)
        else:
            conditions.append(agents.c.kind != AgentKind.ASSISTANT.value)
        if filters.team:
            conditions.append(func.lower(agents.c.team) == filters.team.lower())
        if filters.tag:
            conditions.append(agents.c.tags.contains([filters.tag]))
        if filters.lifecycle:
            conditions.append(agents.c.lifecycle == filters.lifecycle.value)
        if filters.visibility:
            conditions.append(agents.c.visibility == filters.visibility.value)
        if filters.owner_id:
            conditions.append(agents.c.owner_id == filters.owner_id)
        if after is not None:
            created_at, agent_id = after
            conditions.append(
                or_(
                    agents.c.created_at < created_at,
                    and_(agents.c.created_at == created_at, agents.c.id < agent_id),
                )
            )
        query = (
            select(agents)
            .where(*conditions)
            .order_by(agents.c.created_at.desc(), agents.c.id.desc())
            .limit(limit)
        )
        return [_agent(row) for row in await self._conn.execute(query)]

    async def list_similarity_candidates(self, actor: Actor) -> list[Agent]:
        query = select(agents).where(
            agents.c.tenant_id == actor.tenant_id,
            visible_to(actor),
            agents.c.lifecycle != Lifecycle.RETIRED.value,
            agents.c.kind != AgentKind.ASSISTANT.value,
        )
        return [_agent(row) for row in await self._conn.execute(query)]

    async def name_taken(self, tenant_id: UUID, name: str, exclude: UUID | None = None) -> bool:
        query = select(agents.c.id).where(
            agents.c.tenant_id == tenant_id, func.lower(agents.c.name) == name.lower()
        )
        if exclude is not None:
            query = query.where(agents.c.id != exclude)
        return (await self._conn.execute(query.limit(1))).first() is not None

    async def insert_agent(self, agent: Agent) -> None:
        await self._conn.execute(
            insert(agents).values(
                id=agent.id,
                tenant_id=agent.tenant_id,
                created_at=agent.created_at,
                **_agent_values(agent),
            )
        )

    async def save_agent(self, agent: Agent) -> None:
        await self._conn.execute(
            update(agents)
            .where(agents.c.tenant_id == agent.tenant_id, agents.c.id == agent.id)
            .values(**_agent_values(agent))
        )

    async def permissions(
        self, tenant_id: UUID, user_id: UUID, agent_ids: Sequence[UUID]
    ) -> dict[UUID, GrantPermission]:
        if not agent_ids:
            return {}
        rows = await self._conn.execute(
            select(agent_grants.c.agent_id, agent_grants.c.permission).where(
                agent_grants.c.tenant_id == tenant_id,
                agent_grants.c.user_id == user_id,
                agent_grants.c.agent_id.in_(list(agent_ids)),
            )
        )
        return {row.agent_id: GrantPermission(row.permission) for row in rows}

    async def grants(self, tenant_id: UUID, agent_id: UUID) -> list[Grant]:
        rows = await self._conn.execute(
            select(agent_grants)
            .where(agent_grants.c.tenant_id == tenant_id, agent_grants.c.agent_id == agent_id)
            .order_by(agent_grants.c.granted_at, agent_grants.c.user_id)
        )
        return [_grant(row) for row in rows]

    async def put_grant(self, tenant_id: UUID, grant: Grant) -> None:
        values = {
            "permission": grant.permission.value,
            "granted_by": grant.granted_by,
            "granted_at": grant.granted_at,
        }
        await self._conn.execute(
            pg_insert(agent_grants)
            .values(tenant_id=tenant_id, agent_id=grant.agent_id, user_id=grant.user_id, **values)
            .on_conflict_do_update(index_elements=["tenant_id", "agent_id", "user_id"], set_=values)
        )

    async def delete_grant(self, tenant_id: UUID, agent_id: UUID, user_id: UUID) -> bool:
        result = await self._conn.execute(
            delete(agent_grants)
            .where(
                agent_grants.c.tenant_id == tenant_id,
                agent_grants.c.agent_id == agent_id,
                agent_grants.c.user_id == user_id,
            )
            .returning(agent_grants.c.user_id)
        )
        return result.first() is not None

    async def versions(
        self,
        tenant_id: UUID,
        agent_id: UUID,
        *,
        before: int | None = None,
        limit: int | None = None,
    ) -> list[Version]:
        query = select(agent_versions).where(
            agent_versions.c.tenant_id == tenant_id, agent_versions.c.agent_id == agent_id
        )
        if before is not None:
            query = query.where(agent_versions.c.version < before)
        query = query.order_by(agent_versions.c.version.desc())
        if limit is not None:
            query = query.limit(limit)
        return [_version(row) for row in await self._conn.execute(query)]

    async def get_version(self, tenant_id: UUID, agent_id: UUID, version: int) -> Version | None:
        row = (
            await self._conn.execute(
                select(agent_versions).where(
                    agent_versions.c.tenant_id == tenant_id,
                    agent_versions.c.agent_id == agent_id,
                    agent_versions.c.version == version,
                )
            )
        ).first()
        return _version(row) if row else None

    async def insert_version(self, version: Version) -> None:
        await self._conn.execute(
            insert(agent_versions).values(
                tenant_id=version.tenant_id,
                agent_id=version.agent_id,
                version=version.version,
                status=version.status.value,
                digest=version.digest,
                source=version.source.value,
                snapshot=version.snapshot,
                source_ref=version.source_ref,
                published_by=version.published_by,
                published_at=version.published_at,
            )
        )

    async def save_version(self, version: Version) -> None:
        await self._conn.execute(
            update(agent_versions)
            .where(
                agent_versions.c.tenant_id == version.tenant_id,
                agent_versions.c.agent_id == version.agent_id,
                agent_versions.c.version == version.version,
            )
            .values(
                status=version.status.value,
                withdrawn_at=version.withdrawn_at,
                withdrawn_by=version.withdrawn_by,
                withdraw_reason=version.withdraw_reason,
            )
        )

    async def reserve_idempotency(
        self, tenant_id: UUID, scope: str, key: str, request_hash: str
    ) -> IdempotencyRecord | None:
        inserted = await self._conn.execute(
            pg_insert(idempotency_keys)
            .values(tenant_id=tenant_id, scope=scope, key=key, request_hash=request_hash)
            .on_conflict_do_nothing()
            .returning(idempotency_keys.c.key)
        )
        if inserted.first() is not None:
            return None
        row = (
            await self._conn.execute(
                select(idempotency_keys).where(
                    idempotency_keys.c.tenant_id == tenant_id,
                    idempotency_keys.c.scope == scope,
                    idempotency_keys.c.key == key,
                )
            )
        ).one()
        return IdempotencyRecord(row.request_hash, row.resource_id, row.resource_version)

    async def complete_idempotency(
        self, tenant_id: UUID, scope: str, key: str, resource_id: UUID, resource_version: int | None
    ) -> None:
        await self._conn.execute(
            update(idempotency_keys)
            .where(
                idempotency_keys.c.tenant_id == tenant_id,
                idempotency_keys.c.scope == scope,
                idempotency_keys.c.key == key,
            )
            .values(resource_id=resource_id, resource_version=resource_version)
        )

    async def insert_import(self, item: CardImport) -> None:
        await self._conn.execute(
            insert(card_imports).values(
                id=item.id,
                tenant_id=item.tenant_id,
                status=item.status.value,
                card_digest=item.card_digest,
                proposal=item.proposal,
                warnings=item.warnings,
                created_by=item.created_by,
                created_at=item.created_at,
            )
        )

    async def get_import(
        self, tenant_id: UUID, import_id: UUID, *, lock: bool = False
    ) -> CardImport | None:
        query = select(card_imports).where(
            card_imports.c.tenant_id == tenant_id, card_imports.c.id == import_id
        )
        if lock:
            query = query.with_for_update()
        row = (await self._conn.execute(query)).first()
        return _import(row) if row else None

    async def save_import(self, item: CardImport) -> None:
        await self._conn.execute(
            update(card_imports)
            .where(card_imports.c.tenant_id == item.tenant_id, card_imports.c.id == item.id)
            .values(
                status=item.status.value,
                decided_by=item.decided_by,
                decided_at=item.decided_at,
                agent_id=item.agent_id,
            )
        )

    async def list_imports(
        self,
        tenant_id: UUID,
        status: ImportStatus | None,
        after: tuple[datetime, UUID] | None,
        limit: int,
    ) -> list[CardImport]:
        query = select(card_imports).where(card_imports.c.tenant_id == tenant_id)
        if status is not None:
            query = query.where(card_imports.c.status == status.value)
        if after is not None:
            created_at, item_id = after
            query = query.where(
                or_(
                    card_imports.c.created_at < created_at,
                    and_(card_imports.c.created_at == created_at, card_imports.c.id < item_id),
                )
            )
        query = query.order_by(card_imports.c.created_at.desc(), card_imports.c.id.desc())
        return [_import(row) for row in await self._conn.execute(query.limit(limit))]

    async def export_agents(
        self, tenant_id: UUID | None, after: tuple[datetime, UUID] | None, limit: int
    ) -> list[AgentBundle]:
        query = select(agents)
        if tenant_id is not None:
            query = query.where(agents.c.tenant_id == tenant_id)
        if after is not None:
            created_at, agent_id = after
            query = query.where(
                or_(
                    agents.c.created_at > created_at,
                    and_(agents.c.created_at == created_at, agents.c.id > agent_id),
                )
            )
        query = query.order_by(agents.c.created_at, agents.c.id).limit(limit)
        bundles = [AgentBundle(_agent(row)) for row in await self._conn.execute(query)]
        for bundle in bundles:
            bundle.grants = await self.grants(bundle.agent.tenant_id, bundle.agent.id)
            bundle.versions = await self.versions(
                bundle.agent.tenant_id, bundle.agent.id, limit=100
            )
        return bundles

    async def emit(self, event: DomainEvent) -> None:
        envelope = EventEnvelope.new(
            event.ref,
            producer=PRODUCER,
            tenant_id=event.tenant_id,
            data=event.data,
            correlation_id=current_correlation_id(),
        )
        await enqueue(self._conn, event_outbox, envelope)


class SqlUnitOfWork:
    """One database transaction per use case; events commit atomically with state."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine

    @asynccontextmanager
    async def __call__(self) -> AsyncIterator[Repository]:
        async with self._engine.begin() as conn:
            yield SqlRepository(conn)
