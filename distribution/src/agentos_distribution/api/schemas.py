from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from agentos_distribution.domain.catalog import ChannelProfile
from agentos_distribution.domain.channels import (
    Channel,
    ChannelState,
    ChannelType,
    EvidenceKind,
    SetupStatus,
)
from agentos_distribution.domain.credentials import Credential
from agentos_distribution.domain.records import AuditRecord, EvidenceRecord


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ChannelCreate(_In):
    type: ChannelType
    agent_id: UUID
    agent_version: int = Field(ge=1)
    display_name: str = Field(min_length=1, max_length=120)
    public_mcp_url: str | None = Field(default=None, max_length=2048)


class ChannelUpdate(_In):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    public_mcp_url: str | None = Field(default=None, max_length=2048)


class ConnectionTestRequest(_In):
    target: Literal["local", "external"] = "local"


class PublicationRequest(_In):
    reference_url: str = Field(min_length=1, max_length=2048)


class CredentialCreate(_In):
    name: str = Field(min_length=1, max_length=120)
    channel_id: UUID | None = None
    ttl_days: int | None = Field(default=None, ge=1, le=90)


class ChannelTypeOut(BaseModel):
    type: ChannelType
    label: str
    guide: str
    transport: str
    platform_auth: list[str]
    accepts_local_credential: bool
    publication: str
    prerequisites: list[str]
    sources: list[str]

    @classmethod
    def of(cls, profile: ChannelProfile) -> "ChannelTypeOut":
        return cls(
            type=profile.type,
            label=profile.label,
            guide=profile.guide,
            transport=profile.transport,
            platform_auth=list(profile.platform_auth),
            accepts_local_credential=profile.accepts_static_credential,
            publication=profile.publication,
            prerequisites=list(profile.prerequisites),
            sources=list(profile.sources),
        )


class ChannelOut(BaseModel):
    id: UUID
    type: ChannelType
    agent_id: UUID
    agent_version: int
    display_name: str
    public_mcp_url: str | None
    setup_status: SetupStatus
    state: ChannelState
    state_reason: str | None
    created_at: datetime
    updated_at: datetime

    @classmethod
    def of(cls, channel: Channel) -> "ChannelOut":
        return cls(
            id=channel.id,
            type=channel.type,
            agent_id=channel.agent_id,
            agent_version=channel.agent_version,
            display_name=channel.display_name,
            public_mcp_url=channel.public_mcp_url,
            setup_status=channel.setup_status,
            state=channel.state,
            state_reason=channel.state_reason,
            created_at=channel.created_at,
            updated_at=channel.updated_at,
        )


class EvidenceOut(BaseModel):
    id: UUID
    kind: EvidenceKind
    passed: bool
    reason: str | None
    status_before: SetupStatus
    status_after: SetupStatus
    recorded_by: UUID | None
    recorded_at: datetime
    details: dict[str, Any]

    @classmethod
    def of(cls, record: EvidenceRecord) -> "EvidenceOut":
        return cls(
            id=record.id,
            kind=record.kind,
            passed=record.passed,
            reason=record.reason,
            status_before=record.status_before,
            status_after=record.status_after,
            recorded_by=record.recorded_by,
            recorded_at=record.recorded_at,
            details=record.details,
        )


class ChannelDetailOut(ChannelOut):
    profile: ChannelTypeOut
    evidence: list[EvidenceOut]


class ChannelEvidenceOut(BaseModel):
    channel: ChannelOut
    evidence: EvidenceOut


class ChannelPage(BaseModel):
    items: list[ChannelOut]
    next_cursor: str | None


class CredentialOut(BaseModel):
    id: UUID
    name: str
    display_prefix: str
    channel_id: UUID | None
    status: Literal["active", "revoked", "expired"]
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    last_used_at: datetime | None

    @classmethod
    def of(cls, credential: Credential) -> "CredentialOut":
        denial = credential.denial(datetime.now(UTC))
        status: Literal["active", "revoked", "expired"] = (
            "active"
            if denial is None
            else "revoked"
            if denial == "credential_revoked"
            else "expired"
        )
        return cls(
            id=credential.id,
            name=credential.name,
            display_prefix=credential.display_prefix,
            channel_id=credential.channel_id,
            status=status,
            created_at=credential.created_at,
            expires_at=credential.expires_at,
            revoked_at=credential.revoked_at,
            last_used_at=credential.last_used_at,
        )


class IssuedCredentialOut(CredentialOut):
    token: str = Field(description="Shown once. Agent OS stores only its SHA-256 hash.")


class CredentialPage(BaseModel):
    items: list[CredentialOut]
    next_cursor: str | None


class AuditOut(BaseModel):
    id: UUID
    occurred_at: datetime
    actor_type: str
    actor_id: UUID | None
    action: str
    outcome: str
    reason: str | None
    agent_id: UUID | None
    agent_version: int | None
    channel_id: UUID | None
    credential_id: UUID | None
    run_id: str | None
    correlation_id: str | None
    duration_ms: int | None
    input_bytes: int | None
    output_bytes: int | None
    result_count: int | None

    @classmethod
    def of(cls, record: AuditRecord) -> "AuditOut":
        return cls(
            id=record.id,
            occurred_at=record.occurred_at,
            actor_type=record.actor_type.value,
            actor_id=record.actor_id,
            action=record.action,
            outcome=record.outcome.value,
            reason=record.reason,
            agent_id=record.agent_id,
            agent_version=record.agent_version,
            channel_id=record.channel_id,
            credential_id=record.credential_id,
            run_id=record.run_id,
            correlation_id=record.correlation_id,
            duration_ms=record.duration_ms,
            input_bytes=record.input_bytes,
            output_bytes=record.output_bytes,
            result_count=record.result_count,
        )


class AuditPage(BaseModel):
    items: list[AuditOut]
    next_cursor: str | None


class EndpointOut(BaseModel):
    mcp_path: str
    gateway_mcp_url: str
    transport: Literal["streamable_http"] = "streamable_http"
    credential_headers: list[str]
    tools: list[str]
    local_credentials: bool
    external_calls: bool
