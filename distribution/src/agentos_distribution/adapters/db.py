"""PostgreSQL persistence (SQLAlchemy Core). Every query filters by tenant_id except the
credential-hash lookup, which is how a bearer credential finds its tenant."""

from collections.abc import AsyncIterator, Sequence
from contextlib import asynccontextmanager
from datetime import datetime
from typing import Any
from uuid import UUID

from agentos_messaging import EventEnvelope
from agentos_messaging.outbox import claim, inbox_table
from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKeyConstraint,
    Index,
    Integer,
    MetaData,
    Row,
    String,
    Table,
    UniqueConstraint,
    Uuid,
    func,
    insert,
    select,
    text,
    tuple_,
    update,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine, create_async_engine

from agentos_distribution.domain.channels import (
    Channel,
    ChannelState,
    ChannelType,
    EvidenceKind,
    SetupStatus,
)
from agentos_distribution.domain.credentials import Credential, CredentialKind
from agentos_distribution.domain.records import (
    ActorType,
    AuditRecord,
    EvidenceRecord,
    InvocationRecord,
    Outcome,
)

metadata = MetaData()


def _in(column: str, values: Sequence[str]) -> str:
    return f"{column} IN ({', '.join(repr(v) for v in values)})"


channels = Table(
    "channels",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("type", String(20), nullable=False),
    Column("agent_id", Uuid, nullable=False),
    Column("agent_version", Integer, nullable=False),
    Column("display_name", String(120), nullable=False),
    Column("public_mcp_url", String(2048)),
    Column("setup_status", String(30), nullable=False),
    Column("state", String(20), nullable=False),
    Column("state_reason", String(60)),
    Column("created_by", Uuid, nullable=False),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("tenant_id", "id", name="uq_channels_tenant_id"),
    CheckConstraint(_in("type", [t.value for t in ChannelType]), name="ck_channels_type"),
    CheckConstraint(
        _in("setup_status", [s.value for s in SetupStatus]), name="ck_channels_setup_status"
    ),
    CheckConstraint(_in("state", [s.value for s in ChannelState]), name="ck_channels_state"),
    CheckConstraint("agent_version >= 1", name="ck_channels_agent_version"),
    Index(
        "uq_channels_live_target",
        "tenant_id",
        "type",
        "agent_id",
        "agent_version",
        unique=True,
        postgresql_where=text("state <> 'revoked'"),
    ),
    Index("ix_channels_tenant_created", "tenant_id", "created_at", "id"),
)

credentials = Table(
    "credentials",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("name", String(120), nullable=False),
    Column("kind", String(20), nullable=False),
    Column("display_prefix", String(20), nullable=False),
    Column("token_hash", String(64), nullable=False),
    Column("channel_id", Uuid),
    Column("created_by", Uuid),
    Column("created_at", DateTime(timezone=True), nullable=False),
    Column("expires_at", DateTime(timezone=True), nullable=False),
    Column("revoked_at", DateTime(timezone=True)),
    Column("last_used_at", DateTime(timezone=True)),
    UniqueConstraint("token_hash", name="uq_credentials_token_hash"),
    ForeignKeyConstraint(
        ["tenant_id", "channel_id"],
        ["channels.tenant_id", "channels.id"],
        name="fk_credentials_channel",
    ),
    CheckConstraint(_in("kind", [k.value for k in CredentialKind]), name="ck_credentials_kind"),
    Index("ix_credentials_tenant_created", "tenant_id", "created_at", "id"),
)

channel_evidence = Table(
    "channel_evidence",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("channel_id", Uuid, nullable=False),
    Column("kind", String(40), nullable=False),
    Column("passed", Boolean, nullable=False),
    Column("reason", String(60)),
    Column("status_before", String(30), nullable=False),
    Column("status_after", String(30), nullable=False),
    Column("details", JSONB, nullable=False, server_default=text("'{}'::jsonb")),
    Column("recorded_by", Uuid),
    Column("recorded_at", DateTime(timezone=True), nullable=False),
    ForeignKeyConstraint(
        ["tenant_id", "channel_id"],
        ["channels.tenant_id", "channels.id"],
        name="fk_channel_evidence_channel",
    ),
    CheckConstraint(_in("kind", [k.value for k in EvidenceKind]), name="ck_channel_evidence_kind"),
    Index("ix_channel_evidence_channel", "tenant_id", "channel_id", "recorded_at"),
)

approvals = Table(
    "approvals",
    metadata,
    Column("tenant_id", Uuid, primary_key=True),
    Column("agent_id", Uuid, primary_key=True),
    Column("agent_version", Integer, primary_key=True),
    Column("scope", String(60), primary_key=True),
    Column("decision", String(20), nullable=False),
    Column("approval_id", Uuid, nullable=False),
    Column("decided_at", DateTime(timezone=True), nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
    CheckConstraint(
        _in("decision", ["approved", "rejected", "revoked"]), name="ck_approvals_decision"
    ),
)

invocations = Table(
    "invocations",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("run_id", String(200), nullable=False),
    Column("agent_id", Uuid, nullable=False),
    Column("agent_version", Integer, nullable=False),
    Column("actor_type", String(20), nullable=False),
    Column("actor_id", Uuid, nullable=False),
    Column("channel_id", Uuid),
    Column("created_at", DateTime(timezone=True), nullable=False),
    UniqueConstraint("tenant_id", "run_id", name="uq_invocations_tenant_run"),
)

audit_events = Table(
    "audit_events",
    metadata,
    Column("id", Uuid, primary_key=True),
    Column("tenant_id", Uuid, nullable=False),
    Column("occurred_at", DateTime(timezone=True), nullable=False),
    Column("actor_type", String(20), nullable=False),
    Column("actor_id", Uuid),
    Column("action", String(60), nullable=False),
    Column("outcome", String(10), nullable=False),
    Column("reason", String(60)),
    Column("agent_id", Uuid),
    Column("agent_version", Integer),
    Column("channel_id", Uuid),
    Column("credential_id", Uuid),
    Column("run_id", String(200)),
    Column("correlation_id", String(100)),
    Column("duration_ms", Integer),
    Column("input_bytes", Integer),
    Column("output_bytes", Integer),
    Column("result_count", Integer),
    CheckConstraint(_in("outcome", [o.value for o in Outcome]), name="ck_audit_events_outcome"),
    Index("ix_audit_events_tenant_occurred", "tenant_id", "occurred_at", "id"),
)

event_inbox = inbox_table(metadata)


class DuplicateError(Exception):
    pass


def _channel(row: Row[Any]) -> Channel:
    return Channel(
        id=row.id,
        tenant_id=row.tenant_id,
        type=ChannelType(row.type),
        agent_id=row.agent_id,
        agent_version=row.agent_version,
        display_name=row.display_name,
        public_mcp_url=row.public_mcp_url,
        setup_status=SetupStatus(row.setup_status),
        state=ChannelState(row.state),
        state_reason=row.state_reason,
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _credential(row: Row[Any]) -> Credential:
    return Credential(
        id=row.id,
        tenant_id=row.tenant_id,
        name=row.name,
        kind=CredentialKind(row.kind),
        display_prefix=row.display_prefix,
        channel_id=row.channel_id,
        created_by=row.created_by,
        created_at=row.created_at,
        expires_at=row.expires_at,
        revoked_at=row.revoked_at,
        last_used_at=row.last_used_at,
    )


def _evidence(row: Row[Any]) -> EvidenceRecord:
    return EvidenceRecord(
        id=row.id,
        tenant_id=row.tenant_id,
        channel_id=row.channel_id,
        kind=EvidenceKind(row.kind),
        passed=row.passed,
        reason=row.reason,
        status_before=SetupStatus(row.status_before),
        status_after=SetupStatus(row.status_after),
        recorded_by=row.recorded_by,
        recorded_at=row.recorded_at,
        details=dict(row.details),
    )


def _audit(row: Row[Any]) -> AuditRecord:
    values = row._asdict()
    values["actor_type"] = ActorType(values["actor_type"])
    values["outcome"] = Outcome(values["outcome"])
    return AuditRecord(**values)


def _invocation(row: Row[Any]) -> InvocationRecord:
    values = row._asdict()
    values["actor_type"] = ActorType(values["actor_type"])
    return InvocationRecord(**values)


def _page_after(table: Table, time_column: str, after: tuple[datetime, UUID] | None) -> Any:
    if after is None:
        return text("TRUE")
    return tuple_(table.c[time_column], table.c.id) < tuple_(after[0], after[1])


class Repository:
    """Queries bound to one transaction."""

    def __init__(self, conn: AsyncConnection) -> None:
        self.conn = conn

    async def add_channel(self, channel: Channel) -> None:
        try:
            async with self.conn.begin_nested():
                await self.conn.execute(insert(channels).values(**_channel_values(channel)))
        except IntegrityError as exc:
            raise DuplicateError from exc

    async def update_channel(self, channel: Channel) -> None:
        values = _channel_values(channel)
        await self.conn.execute(
            update(channels)
            .where(channels.c.tenant_id == channel.tenant_id, channels.c.id == channel.id)
            .values(
                setup_status=values["setup_status"],
                state=values["state"],
                state_reason=values["state_reason"],
                public_mcp_url=values["public_mcp_url"],
                display_name=values["display_name"],
                updated_at=values["updated_at"],
            )
        )

    async def channel(
        self, tenant_id: UUID, channel_id: UUID, *, for_update: bool = False
    ) -> Channel | None:
        query = select(channels).where(
            channels.c.tenant_id == tenant_id, channels.c.id == channel_id
        )
        if for_update:
            query = query.with_for_update()
        row = (await self.conn.execute(query)).first()
        return _channel(row) if row else None

    async def channels(
        self,
        tenant_id: UUID,
        *,
        after: tuple[datetime, UUID] | None,
        limit: int,
        agent_id: UUID | None = None,
    ) -> list[Channel]:
        query = select(channels).where(
            channels.c.tenant_id == tenant_id, _page_after(channels, "created_at", after)
        )
        if agent_id is not None:
            query = query.where(channels.c.agent_id == agent_id)
        query = query.order_by(channels.c.created_at.desc(), channels.c.id.desc()).limit(limit)
        return [_channel(row) for row in (await self.conn.execute(query)).all()]

    async def live_channels_for(
        self, tenant_id: UUID, agent_id: UUID, agent_version: int, *, for_update: bool = False
    ) -> list[Channel]:
        query = select(channels).where(
            channels.c.tenant_id == tenant_id,
            channels.c.agent_id == agent_id,
            channels.c.agent_version == agent_version,
            channels.c.state == ChannelState.ACTIVE.value,
        )
        if for_update:
            query = query.with_for_update()
        return [_channel(row) for row in (await self.conn.execute(query)).all()]

    async def add_credential(self, credential: Credential, token_hash: str) -> None:
        await self.conn.execute(
            insert(credentials).values(
                id=credential.id,
                tenant_id=credential.tenant_id,
                name=credential.name,
                kind=credential.kind.value,
                display_prefix=credential.display_prefix,
                token_hash=token_hash,
                channel_id=credential.channel_id,
                created_by=credential.created_by,
                created_at=credential.created_at,
                expires_at=credential.expires_at,
                revoked_at=credential.revoked_at,
                last_used_at=credential.last_used_at,
            )
        )

    async def credential_by_hash(self, token_hash: str) -> Credential | None:
        row = (
            await self.conn.execute(
                select(credentials).where(credentials.c.token_hash == token_hash)
            )
        ).first()
        return _credential(row) if row else None

    async def credential(self, tenant_id: UUID, credential_id: UUID) -> Credential | None:
        row = (
            await self.conn.execute(
                select(credentials).where(
                    credentials.c.tenant_id == tenant_id, credentials.c.id == credential_id
                )
            )
        ).first()
        return _credential(row) if row else None

    async def credentials(
        self, tenant_id: UUID, *, after: tuple[datetime, UUID] | None, limit: int
    ) -> list[Credential]:
        query = (
            select(credentials)
            .where(
                credentials.c.tenant_id == tenant_id,
                credentials.c.kind == CredentialKind.LOCAL_TEST.value,
                _page_after(credentials, "created_at", after),
            )
            .order_by(credentials.c.created_at.desc(), credentials.c.id.desc())
            .limit(limit)
        )
        return [_credential(row) for row in (await self.conn.execute(query)).all()]

    async def revoke_credential(self, tenant_id: UUID, credential_id: UUID, now: datetime) -> None:
        await self.conn.execute(
            update(credentials)
            .where(
                credentials.c.tenant_id == tenant_id,
                credentials.c.id == credential_id,
                credentials.c.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )

    async def revoke_channel_credentials(
        self, tenant_id: UUID, channel_id: UUID, now: datetime
    ) -> int:
        result = await self.conn.execute(
            update(credentials)
            .where(
                credentials.c.tenant_id == tenant_id,
                credentials.c.channel_id == channel_id,
                credentials.c.revoked_at.is_(None),
            )
            .values(revoked_at=now)
        )
        return int(result.rowcount)

    async def touch_credential(self, tenant_id: UUID, credential_id: UUID, now: datetime) -> None:
        await self.conn.execute(
            update(credentials)
            .where(credentials.c.tenant_id == tenant_id, credentials.c.id == credential_id)
            .values(last_used_at=now)
        )

    async def add_evidence(self, record: EvidenceRecord) -> None:
        await self.conn.execute(
            insert(channel_evidence).values(
                id=record.id,
                tenant_id=record.tenant_id,
                channel_id=record.channel_id,
                kind=record.kind.value,
                passed=record.passed,
                reason=record.reason,
                status_before=record.status_before.value,
                status_after=record.status_after.value,
                details=record.details,
                recorded_by=record.recorded_by,
                recorded_at=record.recorded_at,
            )
        )

    async def evidence(self, tenant_id: UUID, channel_id: UUID, limit: int) -> list[EvidenceRecord]:
        query = (
            select(channel_evidence)
            .where(
                channel_evidence.c.tenant_id == tenant_id,
                channel_evidence.c.channel_id == channel_id,
            )
            .order_by(channel_evidence.c.recorded_at.desc(), channel_evidence.c.id.desc())
            .limit(limit)
        )
        return [_evidence(row) for row in (await self.conn.execute(query)).all()]

    async def add_audit(self, record: AuditRecord) -> None:
        values = {name: getattr(record, name) for name in audit_events.c.keys()}
        values["actor_type"] = record.actor_type.value
        values["outcome"] = record.outcome.value
        await self.conn.execute(insert(audit_events).values(**values))

    async def audit(
        self,
        tenant_id: UUID,
        *,
        after: tuple[datetime, UUID] | None,
        limit: int,
        action: str | None = None,
    ) -> list[AuditRecord]:
        query = select(audit_events).where(
            audit_events.c.tenant_id == tenant_id, _page_after(audit_events, "occurred_at", after)
        )
        if action is not None:
            query = query.where(audit_events.c.action == action)
        query = query.order_by(audit_events.c.occurred_at.desc(), audit_events.c.id.desc()).limit(
            limit
        )
        return [_audit(row) for row in (await self.conn.execute(query)).all()]

    async def add_invocation(self, record: InvocationRecord) -> None:
        await self.conn.execute(
            insert(invocations).values(
                id=record.id,
                tenant_id=record.tenant_id,
                run_id=record.run_id,
                agent_id=record.agent_id,
                agent_version=record.agent_version,
                actor_type=record.actor_type.value,
                actor_id=record.actor_id,
                channel_id=record.channel_id,
                created_at=record.created_at,
            )
        )

    async def invocation(self, tenant_id: UUID, run_id: str) -> InvocationRecord | None:
        row = (
            await self.conn.execute(
                select(invocations).where(
                    invocations.c.tenant_id == tenant_id, invocations.c.run_id == run_id
                )
            )
        ).first()
        return _invocation(row) if row else None

    async def claim_event(self, envelope: EventEnvelope, consumer: str) -> bool:
        return await claim(self.conn, event_inbox, envelope, consumer)

    async def record_approval(
        self,
        *,
        tenant_id: UUID,
        agent_id: UUID,
        agent_version: int,
        scope: str,
        decision: str,
        approval_id: UUID,
        decided_at: datetime,
        now: datetime,
    ) -> bool:
        """Keep the latest decision per version and scope; older redeliveries do not win.
        Returns whether this decision is now the latest one."""
        statement = pg_insert(approvals).values(
            tenant_id=tenant_id,
            agent_id=agent_id,
            agent_version=agent_version,
            scope=scope,
            decision=decision,
            approval_id=approval_id,
            decided_at=decided_at,
            updated_at=now,
        )
        result = await self.conn.execute(
            statement.on_conflict_do_update(
                index_elements=["tenant_id", "agent_id", "agent_version", "scope"],
                set_={
                    "decision": statement.excluded.decision,
                    "approval_id": statement.excluded.approval_id,
                    "decided_at": statement.excluded.decided_at,
                    "updated_at": statement.excluded.updated_at,
                },
                where=approvals.c.decided_at <= statement.excluded.decided_at,
            ).returning(approvals.c.approval_id)
        )
        return result.first() is not None

    async def distributed_versions(self, tenant_id: UUID, limit: int) -> list[tuple[UUID, int]]:
        """Versions with at least one active channel, most recently configured first."""
        query = (
            select(channels.c.agent_id, channels.c.agent_version)
            .where(
                channels.c.tenant_id == tenant_id,
                channels.c.state == ChannelState.ACTIVE.value,
            )
            .group_by(channels.c.agent_id, channels.c.agent_version)
            .order_by(func.max(channels.c.created_at).desc())
            .limit(limit)
        )
        return [(row.agent_id, row.agent_version) for row in (await self.conn.execute(query)).all()]


def _channel_values(channel: Channel) -> dict[str, Any]:
    return {
        "id": channel.id,
        "tenant_id": channel.tenant_id,
        "type": channel.type.value,
        "agent_id": channel.agent_id,
        "agent_version": channel.agent_version,
        "display_name": channel.display_name,
        "public_mcp_url": channel.public_mcp_url,
        "setup_status": channel.setup_status.value,
        "state": channel.state.value,
        "state_reason": channel.state_reason,
        "created_by": channel.created_by,
        "created_at": channel.created_at,
        "updated_at": channel.updated_at,
    }


class Store:
    def __init__(self, engine: AsyncEngine) -> None:
        self.engine = engine

    @classmethod
    def connect(cls, url: str) -> "Store":
        return cls(create_async_engine(url, pool_pre_ping=True, pool_size=5, max_overflow=5))

    @asynccontextmanager
    async def transaction(self) -> AsyncIterator[Repository]:
        async with self.engine.begin() as conn:
            yield Repository(conn)

    async def check(self) -> None:
        async with self.engine.connect() as conn:
            await conn.execute(text("SELECT 1"))

    async def close(self) -> None:
        await self.engine.dispose()
