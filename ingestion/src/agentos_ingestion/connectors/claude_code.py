"""Claude Code project transcripts (`<root>/<project-dir>/<session>.jsonl`).

Only metadata is read: record type, identifiers, timestamp, model, tool names and the
`message.usage` counters. Text, thinking, tool inputs and tool results are never touched.
"""

import re
from pathlib import PurePosixPath
from typing import Any

from agentos_ingestion.application.ports import LineContext
from agentos_ingestion.connectors.base import JsonlConnector
from agentos_ingestion.domain.diagnostics import QuarantineError
from agentos_ingestion.domain.project_meta import derive_project_metadata
from agentos_ingestion.domain.records import (
    LineResult,
    MessageRecord,
    Role,
    SessionContext,
    ToolKind,
    UsageObservation,
)
from agentos_ingestion.domain.timestamps import parse_timestamp
from agentos_ingestion.domain.tokens import InvalidUsageError, TokenCounts, counter

_TOOL_NAME = re.compile(r"^[A-Za-z0-9_.:-]{1,100}$")
_SYNTHETIC_MODEL = "<synthetic>"


def tool_name(value: Any) -> str | None:
    if isinstance(value, str) and _TOOL_NAME.match(value):
        return value
    return "other" if value is not None else None


def _blocks(message: dict[str, Any]) -> list[dict[str, Any]]:
    content = message.get("content")
    if not isinstance(content, list):
        return []
    return [block for block in content if isinstance(block, dict)]


class ClaudeCodeConnector(JsonlConnector):
    kind: ToolKind = "claude_code"

    def matches(self, relative: PurePosixPath) -> bool:
        return relative.suffix == ".jsonl"

    def normalize(self, obj: dict[str, Any], state: dict[str, Any], ctx: LineContext) -> LineResult:
        record_type = obj.get("type")
        if record_type not in ("user", "assistant"):
            return LineResult()
        raw_session = obj.get("sessionId")
        session_id = (
            raw_session if isinstance(raw_session, str) and raw_session else ctx.relative.stem
        )
        raw_time = obj.get("timestamp")
        occurred_at = parse_timestamp(raw_time)
        if raw_time is not None and occurred_at is None:
            raise QuarantineError("invalid_timestamp")
        raw_uuid = obj.get("uuid")
        record_key = raw_uuid if isinstance(raw_uuid, str) and raw_uuid else f"digest:{ctx.digest}"
        message = obj.get("message")
        message = message if isinstance(message, dict) else {}
        blocks = _blocks(message)
        raw_model = message.get("model")
        synthetic = raw_model == _SYNTHETIC_MODEL
        model = raw_model if isinstance(raw_model, str) and not synthetic else None

        role: Role
        name: str | None = None
        if record_type == "user":
            role = "tool_result" if any(b.get("type") == "tool_result" for b in blocks) else "user"
        else:
            tool_uses = [b for b in blocks if b.get("type") == "tool_use"]
            role = "tool_call" if tool_uses else "assistant"
            name = tool_name(tool_uses[0].get("name")) if tool_uses else None

        project = ctx.relative.parts[0] if len(ctx.relative.parts) > 1 else None
        meta = derive_project_metadata(cwd=obj.get("cwd"), branch=obj.get("gitBranch"))
        result = LineResult(
            records=[MessageRecord(record_key, session_id, role, occurred_at, name, model)],
            session=SessionContext(session_id, project, occurred_at, meta),
        )
        usage = message.get("usage")
        # Claude Code writes locally generated error replies with a placeholder model and zero
        # usage; they are not model calls.
        if record_type == "assistant" and isinstance(usage, dict) and not synthetic:
            try:
                tokens = TokenCounts(
                    input_uncached=counter(usage.get("input_tokens")),
                    cache_read=counter(usage.get("cache_read_input_tokens")),
                    cache_write=counter(usage.get("cache_creation_input_tokens")),
                    output=counter(usage.get("output_tokens")),
                )
            except InvalidUsageError as exc:
                raise QuarantineError("invalid_usage") from exc
            if tokens.reported:
                if occurred_at is None:
                    raise QuarantineError("invalid_timestamp")
                message_id = message.get("id") if isinstance(message.get("id"), str) else None
                # Message ids are provider-unique; streaming snapshots and forked sessions repeat
                # them, so they deduplicate across files and sessions.
                identity = f"msg:{message_id}" if message_id else f"record:{record_key}"
                result.usage.append(
                    UsageObservation(
                        identity_scope="",
                        identity=identity,
                        session_id=session_id,
                        invocation_id=message_id,
                        occurred_at=occurred_at,
                        provider="anthropic",
                        model=model or "unknown",
                        tokens=tokens,
                        reconciliation="per_call",
                        open=True,
                    )
                )
        return result
