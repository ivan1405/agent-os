from collections.abc import Sequence
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

from agentos_registry.domain.model import (
    Actor,
    Agent,
    AgentKind,
    CardImport,
    Grant,
    GrantPermission,
    ImportStatus,
    Lifecycle,
    Version,
    Visibility,
)


@dataclass(frozen=True, slots=True)
class DomainEvent:
    ref: str
    tenant_id: UUID
    data: dict[str, Any]


@dataclass(frozen=True, slots=True)
class AgentFilters:
    q: str | None = None
    kind: AgentKind | None = None
    team: str | None = None
    tag: str | None = None
    lifecycle: Lifecycle | None = None
    visibility: Visibility | None = None
    owner_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class IdempotencyRecord:
    request_hash: str
    resource_id: UUID | None
    resource_version: int | None


@dataclass(slots=True)
class AgentBundle:
    agent: Agent
    grants: list[Grant] = field(default_factory=list)
    versions: list[Version] = field(default_factory=list)


class Repository(Protocol):
    async def get_agent(
        self, tenant_id: UUID, agent_id: UUID, *, lock: bool = False
    ) -> Agent | None: ...
    async def list_agents(
        self,
        actor: Actor,
        filters: AgentFilters,
        after: tuple[datetime, UUID] | None,
        limit: int,
    ) -> list[Agent]: ...
    async def list_similarity_candidates(self, actor: Actor) -> list[Agent]: ...
    async def name_taken(self, tenant_id: UUID, name: str, exclude: UUID | None = None) -> bool: ...
    async def insert_agent(self, agent: Agent) -> None: ...
    async def save_agent(self, agent: Agent) -> None: ...
    async def permissions(
        self, tenant_id: UUID, user_id: UUID, agent_ids: Sequence[UUID]
    ) -> dict[UUID, GrantPermission]: ...
    async def grants(self, tenant_id: UUID, agent_id: UUID) -> list[Grant]: ...
    async def put_grant(self, tenant_id: UUID, grant: Grant) -> None: ...
    async def delete_grant(self, tenant_id: UUID, agent_id: UUID, user_id: UUID) -> bool: ...
    async def versions(
        self,
        tenant_id: UUID,
        agent_id: UUID,
        *,
        before: int | None = None,
        limit: int | None = None,
    ) -> list[Version]: ...
    async def get_version(
        self, tenant_id: UUID, agent_id: UUID, version: int
    ) -> Version | None: ...
    async def insert_version(self, version: Version) -> None: ...
    async def save_version(self, version: Version) -> None: ...
    async def reserve_idempotency(
        self, tenant_id: UUID, scope: str, key: str, request_hash: str
    ) -> IdempotencyRecord | None: ...
    async def complete_idempotency(
        self, tenant_id: UUID, scope: str, key: str, resource_id: UUID, resource_version: int | None
    ) -> None: ...
    async def insert_import(self, item: CardImport) -> None: ...
    async def get_import(
        self, tenant_id: UUID, import_id: UUID, *, lock: bool = False
    ) -> CardImport | None: ...
    async def save_import(self, item: CardImport) -> None: ...
    async def list_imports(
        self,
        tenant_id: UUID,
        status: ImportStatus | None,
        after: tuple[datetime, UUID] | None,
        limit: int,
    ) -> list[CardImport]: ...
    async def export_agents(
        self, tenant_id: UUID | None, after: tuple[datetime, UUID] | None, limit: int
    ) -> list[AgentBundle]: ...
    async def emit(self, event: DomainEvent) -> None: ...


class UnitOfWork(Protocol):
    def __call__(self) -> AbstractAsyncContextManager[Repository]: ...
