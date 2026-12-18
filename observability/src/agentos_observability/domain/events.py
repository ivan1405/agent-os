"""Payloads of the consumed events (contracts/events/*/v1). Unknown additive fields are ignored."""

from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator

SourceKind = Literal["native", "claude_code", "codex"]
RunStatus = Literal["succeeded", "failed", "cancelled", "timed_out"]
RUN_STATUSES: tuple[RunStatus, ...] = ("succeeded", "failed", "cancelled", "timed_out")
SOURCES: tuple[SourceKind, ...] = ("native", "claude_code", "codex")
Identifier = Annotated[str, StringConstraints(min_length=1, max_length=300)]
Count = Annotated[int, Field(ge=0)]


class _Model(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class SessionImportedV1(_Model):
    session_id: Identifier
    source: Literal["claude_code", "codex"]
    revision: Annotated[int, Field(ge=1)]
    project_label: Annotated[str, StringConstraints(max_length=200)] | None = None
    started_at: AwareDatetime
    ended_at: AwareDatetime | None = None
    message_count: Count
    usage_record_count: Count
    models: list[Annotated[str, StringConstraints(min_length=1, max_length=200)]] = []

    @model_validator(mode="after")
    def _ordered(self) -> "SessionImportedV1":
        if self.ended_at is not None and self.ended_at < self.started_at:
            raise ValueError("ended_at is before started_at")
        return self


class RunCompletedV1(_Model):
    run_id: Identifier
    agent_id: UUID
    agent_version: Annotated[int, Field(ge=1)]
    status: RunStatus
    mode: Literal["playground", "api", "mcp", "evaluation"]
    started_at: AwareDatetime
    finished_at: AwareDatetime
    tool_call_count: Count | None = None
    usage_ids: list[Identifier]
    error_code: Annotated[str, StringConstraints(max_length=100)] | None = None

    @model_validator(mode="after")
    def _ordered(self) -> "RunCompletedV1":
        if self.finished_at < self.started_at:
            raise ValueError("finished_at is before started_at")
        return self

    @property
    def duration_ms(self) -> int:
        return duration_ms(self.started_at, self.finished_at)


class UsageSource(_Model):
    kind: SourceKind
    run_id: Identifier | None = None
    session_id: Identifier | None = None
    agent_id: UUID | None = None
    agent_version: Annotated[int, Field(ge=1)] | None = None
    simulated: bool = False


class UsageTokens(_Model):
    input_uncached: Count
    cache_read: Count
    cache_write: Count
    output: Count
    reasoning: Count | None = None


class UsagePricing(_Model):
    status: Literal["priced", "missing_rate", "unpriced"]


class UsageRecordedV1(_Model):
    usage_id: Identifier
    source: UsageSource
    occurred_at: AwareDatetime
    provider: Annotated[str, StringConstraints(min_length=1, max_length=100)]
    model: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    tokens: UsageTokens
    pricing: UsagePricing


def duration_ms(started_at: datetime, finished_at: datetime) -> int:
    delta = finished_at - started_at
    return delta.days * 86_400_000 + delta.seconds * 1000 + delta.microseconds // 1000
