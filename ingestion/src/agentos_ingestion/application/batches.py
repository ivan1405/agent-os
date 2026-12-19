"""Normalized batch v1: exporters push already-normalized metadata through the same write path."""

import hashlib
import json
from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agentos_ingestion.adapters.store import LineItem
from agentos_ingestion.domain.records import (
    LineResult,
    MessageRecord,
    SessionContext,
    UsageObservation,
)
from agentos_ingestion.domain.tokens import TokenCounts

SCHEMA_VERSION = 1
MAX_BATCH_BYTES = 8 * 1024 * 1024

Text200 = Annotated[str, Field(min_length=1, max_length=200)]
ToolKindField = Literal["claude_code", "codex", "copilot"]
Count = Annotated[int, Field(ge=0)]


class NormalizedBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    schema_version: Literal[1]
    source_id: UUID
    sessions: list[dict[str, Any]] = Field(default_factory=list, max_length=500)
    records: list[dict[str, Any]] = Field(default_factory=list, max_length=5000)
    usage: list[dict[str, Any]] = Field(default_factory=list, max_length=5000)


class _Item(BaseModel):
    model_config = ConfigDict(extra="ignore", strict=False)
    kind: ToolKindField
    session_id: Text200


class BatchSession(_Item):
    project: Annotated[str, Field(max_length=200)] | None = None
    started_at: datetime | None = None


class BatchRecord(_Item):
    record_id: Text200
    role: Literal["user", "assistant", "tool_call", "tool_result", "system"]
    occurred_at: datetime
    tool_name: Annotated[str, Field(max_length=100, pattern=r"^[A-Za-z0-9_.:-]+$")] | None = None


class BatchTokens(BaseModel):
    model_config = ConfigDict(extra="forbid")
    input_uncached: Count | None = None
    cache_read: Count | None = None
    cache_write: Count | None = None
    output: Count | None = None
    reasoning: Count | None = None


class BatchUsage(_Item):
    invocation_id: Text200
    occurred_at: datetime
    provider: Annotated[str, Field(min_length=1, max_length=60)]
    model: Annotated[str, Field(min_length=1, max_length=120)]
    tokens: BatchTokens


def _aware(value: datetime) -> bool:
    return value.tzinfo is not None


def _digest(item: dict[str, Any]) -> str:
    canonical = json.dumps(item, sort_keys=True, separators=(",", ":"), default=str)
    return hashlib.sha256(canonical.encode()).hexdigest()[:16]


def _record_key(kind: str, session_id: str, record_id: str) -> str:
    # Claude record ids (uuid) are global, matching the JSONL connector; Codex ids are per session.
    return record_id if kind == "claude_code" else f"{session_id}|batch:{record_id}"


def batch_items(batch: NormalizedBatch) -> tuple[list[LineItem], list[dict[str, Any]]]:
    """Validate items one by one; invalid ones become quarantined items and rejections."""
    items: list[LineItem] = []
    rejected: list[dict[str, Any]] = []
    position = 0

    def reject(section: str, index: int, raw: dict[str, Any]) -> None:
        kind = (
            raw.get("kind")
            if raw.get("kind") in ("claude_code", "codex", "copilot")
            else "claude_code"
        )
        items.append(
            LineItem(str(kind), position + 1, position, 0, _digest(raw), quarantine="invalid_item")
        )
        rejected.append({"section": section, "index": index, "code": "invalid_item"})

    for index, raw in enumerate(batch.sessions):
        try:
            session = BatchSession.model_validate(raw)
            if session.started_at is not None and not _aware(session.started_at):
                raise ValueError("naive timestamp")
        except (ValidationError, ValueError):
            reject("sessions", index, raw)
        else:
            context = SessionContext(session.session_id, session.project, session.started_at)
            items.append(
                LineItem(
                    session.kind,
                    position + 1,
                    position,
                    0,
                    _digest(raw),
                    LineResult(session=context),
                )
            )
        position += 1
    for index, raw in enumerate(batch.records):
        try:
            record = BatchRecord.model_validate(raw)
            if not _aware(record.occurred_at):
                raise ValueError("naive timestamp")
        except (ValidationError, ValueError):
            reject("records", index, raw)
        else:
            message = MessageRecord(
                _record_key(record.kind, record.session_id, record.record_id),
                record.session_id,
                record.role,
                record.occurred_at,
                record.tool_name,
            )
            items.append(
                LineItem(
                    record.kind,
                    position + 1,
                    position,
                    0,
                    _digest(raw),
                    LineResult(records=[message]),
                )
            )
        position += 1
    for index, raw in enumerate(batch.usage):
        try:
            usage = BatchUsage.model_validate(raw)
            if not _aware(usage.occurred_at):
                raise ValueError("naive timestamp")
        except (ValidationError, ValueError):
            reject("usage", index, raw)
        else:
            tokens = usage.tokens
            claude = usage.kind == "claude_code"
            observation = UsageObservation(
                identity_scope="" if claude else usage.session_id,
                identity=f"msg:{usage.invocation_id}" if claude else f"inv:{usage.invocation_id}",
                session_id=usage.session_id,
                invocation_id=usage.invocation_id,
                occurred_at=usage.occurred_at,
                provider=usage.provider,
                model=usage.model,
                tokens=TokenCounts(
                    tokens.input_uncached,
                    tokens.cache_read,
                    tokens.cache_write,
                    tokens.output,
                    tokens.reasoning,
                ),
                reconciliation="per_call",
            )
            items.append(
                LineItem(
                    usage.kind,
                    position + 1,
                    position,
                    0,
                    _digest(raw),
                    LineResult(usage=[observation]),
                )
            )
        position += 1
    return items, rejected
