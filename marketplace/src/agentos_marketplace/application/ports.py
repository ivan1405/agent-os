from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Literal, Protocol
from uuid import UUID

from agentos_messaging import EventEnvelope

from agentos_marketplace.domain.model import Actor, AgentProjection, Category, Listing
from agentos_marketplace.domain.social import Comment, Engagement


@dataclass(frozen=True, slots=True)
class GateResult:
    allowed: bool
    required: bool
    status: int
    reason: str


class ApprovalGate(Protocol):
    async def check_listing(
        self, tenant_id: UUID, agent_id: UUID, agent_version: int, digest: str
    ) -> GateResult: ...


@dataclass(frozen=True, slots=True)
class ListingFilters:
    q: str | None = None
    team: str | None = None
    category: Category | None = None
    provider: str | None = None
    kind: str | None = None


class Repository(Protocol):
    async def upsert_projection(self, agent: AgentProjection) -> bool: ...
    async def get_projection(self, tenant_id: UUID, agent_id: UUID) -> AgentProjection | None: ...
    async def list_viewable(
        self, actor: Actor, q: str | None, after: tuple[str, UUID] | None, limit: int
    ) -> list[tuple[AgentProjection, Listing | None]]: ...
    async def search_listings(
        self, actor: Actor, filters: ListingFilters, after: tuple[str, UUID] | None, limit: int
    ) -> list[tuple[Listing, AgentProjection]]: ...
    async def feed_listings(
        self, actor: Actor, filters: ListingFilters, after: tuple[datetime, UUID] | None, limit: int
    ) -> list[tuple[Listing, AgentProjection]]: ...
    async def engagement(self, actor: Actor, listing_ids: list[UUID]) -> dict[UUID, Engagement]: ...
    async def set_engagement(
        self, actor: Actor, listing_id: UUID, kind: Literal["like", "adoption"], enabled: bool
    ) -> None: ...
    async def list_comments(
        self, tenant_id: UUID, listing_id: UUID, after: tuple[datetime, UUID] | None, limit: int
    ) -> list[Comment]: ...
    async def insert_comment(self, tenant_id: UUID, listing_id: UUID, comment: Comment) -> None: ...
    async def get_listing(
        self, tenant_id: UUID, listing_id: UUID, *, lock: bool = False
    ) -> Listing | None: ...
    async def get_listing_for_agent(
        self, tenant_id: UUID, agent_id: UUID, *, lock: bool = False
    ) -> Listing | None: ...
    async def insert_listing(self, listing: Listing) -> None: ...
    async def save_listing(self, listing: Listing) -> None: ...
    async def claim(self, envelope: EventEnvelope, consumer: str) -> bool: ...


class UnitOfWork(Protocol):
    def __call__(self) -> AbstractAsyncContextManager[Repository]: ...


class RegistryGateway(Protocol):
    async def export_page(
        self, cursor: str | None, limit: int
    ) -> tuple[list[dict[str, Any]], str | None]: ...
    async def get_agent(self, tenant_id: UUID, agent_id: UUID) -> dict[str, Any] | None: ...
    async def check_access(
        self,
        actor: Actor,
        action: str,
        agent_id: UUID,
        version: int | None,
    ) -> dict[str, Any]: ...
