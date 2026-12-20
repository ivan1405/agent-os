from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, SecretStr

from agentos_ingestion.domain.records import RemoteKind

Interval = Annotated[int, Field(ge=10, le=86400)]


class ConnectionCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: RemoteKind
    name: Annotated[str, Field(min_length=1, max_length=80, pattern=r"\S")]
    organization: Annotated[str, Field(max_length=140)] | None = None
    environment_url: Annotated[str, Field(max_length=200)] | None = None
    tenant_id: UUID | None = None
    client_id: UUID | None = None
    token: Annotated[SecretStr, Field(min_length=1, max_length=4096)]


class SignInStart(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["copilot_studio", "github_copilot"]


class SignInComplete(BaseModel):
    model_config = ConfigDict(extra="forbid")
    state: Annotated[str, Field(min_length=16, max_length=2048)]
    code: Annotated[SecretStr, Field(min_length=1, max_length=4096)]


class ScopeSelect(BaseModel):
    model_config = ConfigDict(extra="forbid")
    value: Annotated[str, Field(min_length=1, max_length=200)]
    repository: Annotated[str, Field(min_length=1, max_length=100)] | None = None


class SourceCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=1, max_length=80)]
    kind: Literal["claude_code", "codex", "copilot", "normalized_batch"]
    root: str | None = None
    poll_interval_seconds: Interval | None = None
    enabled: bool = True


class SourceUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: Annotated[str, Field(min_length=1, max_length=80)] | None = None
    poll_interval_seconds: Interval | None = None
    enabled: bool | None = None
    agent_id: UUID | None = None


class ImportRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    mode: Literal["incremental", "rescan", "retry"]


class ProjectMapping(BaseModel):
    model_config = ConfigDict(extra="forbid")
    agent_id: UUID | None = None
    alias: Annotated[str, Field(pattern=r"^[A-Za-z0-9][A-Za-z0-9 ._-]{0,59}$")] | None = None
