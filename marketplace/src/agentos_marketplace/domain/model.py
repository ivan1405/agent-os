"""Marketplace entities. Agent projections mirror the registry; listings are owned here."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

Role = Literal["viewer", "builder", "admin"]
LAUNCHABLE = frozenset({"active", "deprecated"})


class ListingStatus(StrEnum):
    PUBLISHED = "published"
    WITHDRAWN = "withdrawn"


class WithdrawalReason(StrEnum):
    MANUAL = "manual"
    APPROVAL_REVOKED = "approval_revoked"


class Category(StrEnum):
    PRODUCTIVITY = "productivity"
    FINANCE = "finance"
    ENGINEERING = "engineering"
    SALES = "sales"
    SUPPORT = "support"
    LEGAL = "legal"
    OPERATIONS = "operations"
    DATA = "data"
    OTHER = "other"


@dataclass(frozen=True, slots=True)
class Actor:
    tenant_id: UUID
    user_id: UUID
    role: Role


@dataclass(slots=True)
class AgentProjection:
    """Read model of a registry agent (GET /internal/v1/agents/{id}), newest revision wins."""

    tenant_id: UUID
    agent_id: UUID
    kind: str
    name: str
    description: str
    owner_id: UUID
    team: str | None
    tags: list[str]
    capabilities: list[str]
    provider: str | None
    protocol: str | None
    endpoint_url: str | None
    visibility: str
    lifecycle: str
    untrusted_fields: list[str]
    revision: int
    latest_version: int | None
    grants: list[dict[str, str]] = field(default_factory=list)
    versions: list[dict[str, Any]] = field(default_factory=list)

    def permission_of(self, user_id: UUID) -> str | None:
        for grant in self.grants:
            if grant["user_id"] == str(user_id):
                return grant["permission"]
        return None

    def version(self, number: int) -> dict[str, Any] | None:
        return next((item for item in self.versions if item["version"] == number), None)


@dataclass(slots=True)
class Listing:
    id: UUID
    tenant_id: UUID
    agent_id: UUID
    status: ListingStatus
    category: Category
    version: int | None
    published_by: UUID
    published_at: datetime
    updated_at: datetime
    withdrawn_by: UUID | None = None
    withdrawn_at: datetime | None = None
    withdrawal_reason: WithdrawalReason | None = None
