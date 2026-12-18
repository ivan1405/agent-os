"""Request and response bodies of contracts/http/marketplace/v1/openapi.yaml."""

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from agentos_marketplace.domain.model import Category, ListingStatus


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class PublishListingRequest(Strict):
    agent_id: UUID
    category: Category
    version: Annotated[int, Field(ge=1)] | None = None


class LaunchRequest(Strict):
    version: Annotated[int, Field(ge=1)] | None = None


class AgentSummaryOut(BaseModel):
    id: UUID
    kind: str
    name: str
    description: str
    owner_id: UUID
    team: str | None
    tags: list[str]
    capabilities: list[str]
    provider: str | None
    protocol: str | None
    lifecycle: str
    untrusted_fields: list[str]


class VersionOut(BaseModel):
    version: int
    status: Literal["published", "withdrawn"]
    digest: str
    source: str | None
    published_at: datetime
    model: dict[str, Any] | None
    tools: list[str]
    capabilities: list[str]


class ListingOut(BaseModel):
    id: UUID
    tenant_id: UUID
    agent_id: UUID
    status: ListingStatus
    category: Category
    pinned_version: int | None
    version: int | None
    available: bool
    offered_version: VersionOut | None
    agent: AgentSummaryOut
    published_by: UUID
    published_at: datetime
    withdrawn_at: datetime | None
    withdrawal_reason: Literal["manual", "approval_revoked"] | None


class ListingDetailOut(ListingOut):
    versions: list[VersionOut]
    can_manage: bool


class ListingPage(BaseModel):
    items: list[ListingOut]
    next_cursor: str | None


class ListingRef(BaseModel):
    id: UUID
    status: ListingStatus
    category: Category


class ListableAgentOut(AgentSummaryOut):
    latest_version: int | None
    listing: ListingRef | None


class ListableAgentPage(BaseModel):
    items: list[ListableAgentOut]
    next_cursor: str | None


class LaunchTarget(BaseModel):
    mode: Literal["hosted", "external"]
    module: str | None
    endpoint_url: str | None
    protocol: str | None


class LaunchHandoffOut(BaseModel):
    listing_id: UUID
    tenant_id: UUID
    agent_id: UUID
    version: int
    digest: str
    kind: str
    target: LaunchTarget
    authorized_at: datetime
