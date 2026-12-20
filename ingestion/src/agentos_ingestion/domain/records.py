"""Normalized, metadata-only shapes every connector produces. No content fields exist."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal

from agentos_ingestion.domain.project_meta import ProjectMetadata
from agentos_ingestion.domain.tokens import TokenCounts

ToolKind = Literal["claude_code", "codex", "copilot"]
RemoteKind = Literal["github_copilot", "openai", "anthropic", "copilot_studio"]
SourceKind = ToolKind | RemoteKind | Literal["normalized_batch"]
Role = Literal["user", "assistant", "tool_call", "tool_result", "system"]
Reconciliation = Literal["per_call", "cumulative_delta", "cumulative_reset", "max_snapshot"]
MESSAGE_ROLES: frozenset[str] = frozenset({"user", "assistant"})


@dataclass(frozen=True, slots=True)
class MessageRecord:
    """One transcript entry, reduced to who, when and which tool. Never its text."""

    record_key: str
    session_id: str
    role: Role
    occurred_at: datetime | None
    tool_name: str | None = None
    model: str | None = None


@dataclass(frozen=True, slots=True)
class UsageObservation:
    """Per-call usage. `identity` + `identity_scope` make the stable, tenant-scoped usage id.

    `open` marks usage a later streaming snapshot of the same call may still enlarge.
    """

    identity_scope: str
    identity: str
    session_id: str
    invocation_id: str | None
    occurred_at: datetime
    provider: str
    model: str
    tokens: TokenCounts
    reconciliation: Reconciliation
    open: bool = False


@dataclass(frozen=True, slots=True)
class SessionContext:
    """Session facts a line reveals. `project` is a raw identifier that is hashed, never stored."""

    session_id: str
    project: str | None
    occurred_at: datetime | None
    project_meta: ProjectMetadata | None = None


@dataclass(slots=True)
class LineResult:
    records: list[MessageRecord] = field(default_factory=list)
    usage: list[UsageObservation] = field(default_factory=list)
    session: SessionContext | None = None
    duplicate: bool = False

    @property
    def empty(self) -> bool:
        return not self.records and not self.usage
