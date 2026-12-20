"""Request and response bodies of contracts/http/registry/v1/openapi.yaml."""

from datetime import datetime
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    AfterValidator,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from agentos_registry.domain.model import (
    AccessAction,
    AgentKind,
    GrantPermission,
    ImportStatus,
    Lifecycle,
    ProvenanceSource,
    Visibility,
)


def _unique(values: list[str]) -> list[str]:
    if len(set(values)) != len(values):
        raise ValueError("items must be unique")
    return values


Tag = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9-]{0,39}$")]
Tags = Annotated[list[Tag], Field(max_length=20), AfterValidator(_unique)]
Capability = Annotated[str, StringConstraints(min_length=1, max_length=60)]
Capabilities = Annotated[list[Capability], Field(max_length=50)]
ToolId = Annotated[str, StringConstraints(pattern=r"^[a-z0-9][a-z0-9._-]{0,79}$")]
Tools = Annotated[list[ToolId], Field(max_length=50)]
Name = Annotated[str, StringConstraints(min_length=1, max_length=120)]
Description = Annotated[str, StringConstraints(min_length=1, max_length=2000)]
Team = Annotated[str, StringConstraints(max_length=80)]
Provider = Annotated[str, StringConstraints(max_length=120)]
Url = Annotated[str, StringConstraints(min_length=1, max_length=500)]
Protocol = Literal["a2a", "mcp", "rest"]
UserRole = Literal["viewer", "builder", "admin"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ModelRef(Strict):
    provider: Annotated[str, StringConstraints(min_length=1, max_length=60)]
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    parameters: dict[str, float | int | str | bool] = Field(default_factory=dict)


class PricingRef(Strict):
    provider: Annotated[str, StringConstraints(max_length=60)] | None = None
    model: Annotated[str, StringConstraints(max_length=120)] | None = None
    rate_version: Annotated[str, StringConstraints(max_length=60)] | None = None
    currency: Literal["USD"] = "USD"


class Endpoint(Strict):
    url: Url
    protocol: Protocol
    protocol_binding: Annotated[str, StringConstraints(max_length=40)] | None = None
    protocol_version: Annotated[str, StringConstraints(max_length=20)] | None = None


class AgentRegistration(Strict):
    kind: Literal["external", "partner", "assistant"]
    name: Name
    description: Description
    owner_id: UUID | None = None
    team: Team | None = None
    tags: Tags = Field(default_factory=list)
    capabilities: Capabilities = Field(default_factory=list)
    provider: Provider | None = None
    protocol: Protocol | None = None
    endpoint_url: Url | None = None
    visibility: Visibility = Visibility.PRIVATE
    lifecycle: Literal["draft", "active"] = "active"


class CloudAgentRegistration(Strict):
    provider: Literal["openai", "anthropic", "github_copilot", "copilot_studio"]
    external_id: Annotated[str, StringConstraints(min_length=1, max_length=400)]
    name: Name
    description: Description | None = None
    model: Annotated[str, StringConstraints(min_length=1, max_length=120)] | None = None
    updated_at: datetime | None = None


_NOT_NULL = ("name", "description", "owner_id", "tags", "capabilities", "visibility", "lifecycle")


class AgentUpdate(Strict):
    name: Name | None = None
    description: Description | None = None
    owner_id: UUID | None = None
    team: Team | None = None
    tags: Tags | None = None
    capabilities: Capabilities | None = None
    provider: Provider | None = None
    protocol: Protocol | None = None
    endpoint_url: Url | None = None
    visibility: Visibility | None = None
    lifecycle: Lifecycle | None = None

    @model_validator(mode="after")
    def _check(self) -> Self:
        if not self.model_fields_set:
            raise ValueError("at least one field is required")
        for name in _NOT_NULL:
            if name in self.model_fields_set and getattr(self, name) is None:
                raise ValueError(f"{name} must not be null")
        return self


class ExternalVersionRequest(Strict):
    model: ModelRef | None = None
    tools: Tools = Field(default_factory=list)
    input_schema: dict[str, Any] | None = None
    pricing_ref: PricingRef | None = None
    endpoint: Endpoint | None = None
    capabilities: Capabilities | None = None
    external_version: Annotated[str, StringConstraints(max_length=40)] | None = None


class WithdrawRequest(Strict):
    reason: Annotated[str, StringConstraints(max_length=200)] | None = None


class GrantRequest(Strict):
    permission: GrantPermission


class NativeAgentCreate(Strict):
    tenant_id: UUID
    owner_id: UUID
    created_by: UUID
    name: Name
    description: Description
    team: Team | None = None
    tags: Tags = Field(default_factory=list)
    capabilities: Capabilities = Field(default_factory=list)
    visibility: Visibility = Visibility.PRIVATE


class NativeSnapshot(Strict):
    instructions: Annotated[str, StringConstraints(min_length=1, max_length=20000)]
    model: ModelRef | None
    tools: Tools = Field(default_factory=list)
    input_schema: dict[str, Any] | None = None
    pricing_ref: PricingRef | None = None
    capabilities: Capabilities | None = None


class SourceRef(Strict):
    draft_id: Annotated[str, StringConstraints(max_length=64)] | None = None
    draft_revision: Annotated[int, Field(ge=0)] | None = None


class NativeVersionCreate(Strict):
    tenant_id: UUID
    published_by: UUID
    published_by_role: UserRole = "builder"
    snapshot: NativeSnapshot
    source_ref: SourceRef | None = None


class PrincipalRef(Strict):
    user_id: UUID
    role: UserRole


class AccessCheckRequest(Strict):
    tenant_id: UUID
    principal: PrincipalRef
    action: AccessAction
    agent_id: UUID
    version: Annotated[int, Field(ge=1)] | None = None


class ImportApproval(Strict):
    name: Name | None = None
    description: Description | None = None
    owner_id: UUID | None = None
    team: Team | None = None
    tags: Tags | None = None
    kind: Literal["external", "partner"] = "external"
    visibility: Visibility = Visibility.PRIVATE
    publish_version: bool = True


# ---- responses -------------------------------------------------------------------------------


class ProvenanceOut(BaseModel):
    external_id: str | None = None
    source: ProvenanceSource
    registered_by: UUID
    import_id: UUID | None
    card_digest: str | None
    untrusted_fields: list[str]


class ExecutionOut(BaseModel):
    mode: Literal["hosted", "external"]
    endpoint_verified: bool


class EffectiveAccessOut(BaseModel):
    view: bool
    launch: bool
    manage: bool
    publish: bool


class AgentBase(BaseModel):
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
    protocol: Protocol | None
    endpoint_url: str | None
    visibility: Visibility
    lifecycle: Lifecycle
    provenance: ProvenanceOut
    execution: ExecutionOut
    latest_version: int | None
    revision: int
    created_at: datetime
    updated_at: datetime


class AgentOut(AgentBase):
    access: EffectiveAccessOut


class AgentPage(BaseModel):
    items: list[AgentOut]
    next_cursor: str | None


class SimilarAgentsQuery(Strict):
    name: Annotated[str, StringConstraints(max_length=120)] = ""
    description: Annotated[str, StringConstraints(max_length=2000)] = ""
    capabilities: Capabilities = Field(default_factory=list)
    tags: Tags = Field(default_factory=list)
    exclude_agent_id: UUID | None = None
    limit: Annotated[int, Field(ge=1, le=100)] = 5


class SimilarAgentOut(BaseModel):
    agent: AgentOut
    score: Annotated[float, Field(ge=0, le=1)]
    reasons: list[str]


class SimilarAgentList(BaseModel):
    items: list[SimilarAgentOut]


class DuplicateClusterOut(BaseModel):
    id: UUID
    score: Annotated[float, Field(ge=0, le=1)]
    reasons: list[str]
    agents: list[AgentOut]


class DuplicateClusterList(BaseModel):
    items: list[DuplicateClusterOut]
    total_agents_in_clusters: Annotated[int, Field(ge=0)]


class GrantOut(BaseModel):
    agent_id: UUID
    user_id: UUID
    permission: GrantPermission
    granted_by: UUID
    granted_at: datetime


class GrantList(BaseModel):
    items: list[GrantOut]


class VersionSummaryOut(BaseModel):
    agent_id: UUID
    version: int
    status: Literal["published", "withdrawn"]
    digest: str
    source: ProvenanceSource
    published_by: UUID
    published_at: datetime
    withdrawn_at: datetime | None
    model: dict[str, Any] | None
    tools: list[str]
    capabilities: list[str]


class PublicSnapshotOut(BaseModel):
    model: dict[str, Any] | None
    tools: list[str]
    input_schema: dict[str, Any] | None
    pricing_ref: dict[str, Any] | None
    endpoint: dict[str, Any] | None
    capabilities: list[str]
    external_version: str | None
    has_instructions: bool


class SnapshotOut(PublicSnapshotOut):
    instructions: str | None


class PublicVersionOut(VersionSummaryOut):
    tenant_id: UUID
    snapshot: PublicSnapshotOut


class InternalVersionOut(VersionSummaryOut):
    tenant_id: UUID
    kind: AgentKind
    snapshot: SnapshotOut


class VersionPage(BaseModel):
    items: list[VersionSummaryOut]
    next_cursor: str | None


class InternalAgentOut(AgentBase):
    grants: list[GrantOut]
    versions: list[VersionSummaryOut]


class CatalogPage(BaseModel):
    items: list[InternalAgentOut]
    next_cursor: str | None


class AccessDecisionOut(BaseModel):
    decision: Literal["allow", "deny"]
    reason: str
    agent_id: UUID
    version: int | None
    version_status: Literal["published", "withdrawn"] | None
    digest: str | None
    kind: AgentKind | None
    endpoint: dict[str, Any] | None = None


class CardImportOut(BaseModel):
    id: UUID
    tenant_id: UUID
    status: ImportStatus
    card_digest: str
    proposal: dict[str, Any]
    warnings: list[dict[str, str]]
    created_by: UUID
    created_at: datetime
    decided_by: UUID | None
    decided_at: datetime | None
    agent_id: UUID | None


class ImportPage(BaseModel):
    items: list[CardImportOut]
    next_cursor: str | None


class ApprovalOut(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    import_: CardImportOut = Field(alias="import")
    agent: AgentOut
