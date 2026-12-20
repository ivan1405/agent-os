"""Catalog entities. Pure data; no I/O."""

from dataclasses import dataclass, field
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal
from uuid import UUID

Role = Literal["viewer", "builder", "admin"]


class AgentKind(StrEnum):
    NATIVE = "native"
    EXTERNAL = "external"
    PARTNER = "partner"
    ASSISTANT = "assistant"


class Lifecycle(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    DEPRECATED = "deprecated"
    RETIRED = "retired"


class Visibility(StrEnum):
    PRIVATE = "private"
    RESTRICTED = "restricted"
    TENANT = "tenant"


class GrantPermission(StrEnum):
    USE = "use"
    MANAGE = "manage"


class AccessAction(StrEnum):
    VIEW = "view"
    LAUNCH = "launch"
    MANAGE = "manage"
    PUBLISH = "publish"


class VersionStatus(StrEnum):
    PUBLISHED = "published"
    WITHDRAWN = "withdrawn"


class ImportStatus(StrEnum):
    PENDING_REVIEW = "pending_review"
    REGISTERED = "registered"
    REJECTED = "rejected"


class ProvenanceSource(StrEnum):
    MANUAL = "manual"
    A2A_CARD = "a2a_card"
    STUDIO = "studio"


@dataclass(frozen=True, slots=True)
class Actor:
    """The user a request acts for, already verified by the caller."""

    tenant_id: UUID
    user_id: UUID
    role: Role


@dataclass(slots=True)
class Provenance:
    source: ProvenanceSource
    registered_by: UUID
    import_id: UUID | None = None
    card_digest: str | None = None
    untrusted_fields: list[str] = field(default_factory=list)
    external_id: str | None = None


@dataclass(slots=True)
class Agent:
    id: UUID
    tenant_id: UUID
    kind: AgentKind
    name: str
    description: str
    owner_id: UUID
    team: str | None
    tags: list[str]
    capabilities: list[str]
    provider: str | None
    protocol: str | None
    endpoint_url: str | None
    visibility: Visibility
    lifecycle: Lifecycle
    provenance: Provenance
    revision: int
    latest_version: int | None
    created_at: datetime
    updated_at: datetime

    @property
    def execution_mode(self) -> str:
        return "hosted" if self.kind is AgentKind.NATIVE else "external"


@dataclass(frozen=True, slots=True)
class Grant:
    agent_id: UUID
    user_id: UUID
    permission: GrantPermission
    granted_by: UUID
    granted_at: datetime


@dataclass(slots=True)
class Version:
    tenant_id: UUID
    agent_id: UUID
    version: int
    status: VersionStatus
    digest: str
    source: ProvenanceSource
    snapshot: dict[str, Any]
    published_by: UUID
    published_at: datetime
    withdrawn_at: datetime | None = None
    withdrawn_by: UUID | None = None
    withdraw_reason: str | None = None
    source_ref: dict[str, Any] | None = None


@dataclass(slots=True)
class CardImport:
    id: UUID
    tenant_id: UUID
    status: ImportStatus
    card_digest: str
    proposal: dict[str, Any]
    warnings: list[dict[str, str]]
    created_by: UUID
    created_at: datetime
    decided_by: UUID | None = None
    decided_at: datetime | None = None
    agent_id: UUID | None = None
