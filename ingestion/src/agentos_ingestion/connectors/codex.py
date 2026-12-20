"""Codex rollouts (`<root>/YYYY/MM/DD/rollout-<timestamp>-<uuid>.jsonl`).

Rows are `{timestamp, type, payload}`. `session_meta` and `turn_context` set session
context; `response_item` rows become message and tool records; `event_msg` rows of type
`token_count` carry usage. Repeated cumulative snapshots are duplicates; per-call deltas
come from `last_token_usage` and fall back to cumulative differences.
"""

import json
import re
from pathlib import PurePosixPath
from typing import Any

from agentos_ingestion.application.ports import LineContext
from agentos_ingestion.connectors.base import JsonlConnector
from agentos_ingestion.connectors.claude_code import tool_name
from agentos_ingestion.domain.diagnostics import QuarantineError
from agentos_ingestion.domain.project_meta import derive_project_metadata
from agentos_ingestion.domain.records import (
    LineResult,
    MessageRecord,
    Reconciliation,
    Role,
    SessionContext,
    ToolKind,
    UsageObservation,
)
from agentos_ingestion.domain.timestamps import parse_timestamp
from agentos_ingestion.domain.tokens import (
    InvalidUsageError,
    TokenCounts,
    counter,
    split_inclusive_input,
)

_UUID_SUFFIX = re.compile(r"([0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12})$")
_COUNTERS = (
    "input_tokens",
    "cached_input_tokens",
    "cache_write_input_tokens",
    "output_tokens",
    "reasoning_output_tokens",
    "total_tokens",
)
_TOOL_CALLS = {
    "function_call": None,
    "custom_tool_call": None,
    "local_shell_call": "local_shell",
    "web_search_call": "web_search",
}
_TOOL_OUTPUTS = ("function_call_output", "custom_tool_call_output")

Usage = dict[str, int | None]


def _usage(value: Any) -> Usage | None:
    if not isinstance(value, dict):
        return None
    try:
        usage = {key: counter(value.get(key)) for key in _COUNTERS}
    except InvalidUsageError as exc:
        raise QuarantineError("invalid_usage") from exc
    if all(number is None for number in usage.values()):
        return None
    if usage["cache_write_input_tokens"] is None and usage["cached_input_tokens"] is not None:
        # Rows that account for cached input but predate the cache-write counter mean 0.
        # A row without any cache counters leaves both unknown.
        usage["cache_write_input_tokens"] = 0
    return usage


def _difference(current: Usage, previous: Usage) -> Usage | None:
    """Per-counter difference, or None if any known counter went down (a reset)."""
    delta: Usage = {}
    for key in _COUNTERS:
        now, before = current[key], previous.get(key)
        if now is None or before is None:
            delta[key] = now if before is None else None
            continue
        if now < before:
            return None
        delta[key] = now - before
    return delta


def _tokens(usage: Usage) -> TokenCounts:
    cache_read = usage["cached_input_tokens"]
    cache_write = usage["cache_write_input_tokens"]
    return TokenCounts(
        input_uncached=split_inclusive_input(usage["input_tokens"], cache_read, cache_write),
        cache_read=cache_read,
        cache_write=cache_write,
        output=usage["output_tokens"],
        reasoning=usage["reasoning_output_tokens"],
    )


def _canonical(usage: Usage) -> str:
    return json.dumps(usage, sort_keys=True, separators=(",", ":"))


def _identity(usage: Usage) -> str:
    """Canonical counters in the form the first release hashed, so usage ids stay stable."""
    if usage["cache_write_input_tokens"] is None and usage["input_tokens"] is not None:
        usage = {**usage, "cache_write_input_tokens": 0}
    return _canonical(usage)


class CodexConnector(JsonlConnector):
    kind: ToolKind = "codex"

    def matches(self, relative: PurePosixPath) -> bool:
        return relative.name.startswith("rollout-") and relative.suffix == ".jsonl"

    def _session_id(self, state: dict[str, Any], ctx: LineContext) -> str:
        current = state.get("session_id")
        if isinstance(current, str) and current:
            return current
        match = _UUID_SUFFIX.search(ctx.relative.stem)
        return match.group(1) if match else f"file:{ctx.file_id}"

    def normalize(self, obj: dict[str, Any], state: dict[str, Any], ctx: LineContext) -> LineResult:
        row_type = obj.get("type")
        payload = obj.get("payload")
        if not isinstance(payload, dict):
            return LineResult()
        raw_time = obj.get("timestamp")
        occurred_at = parse_timestamp(raw_time)

        if row_type == "session_meta":
            if isinstance(payload.get("id"), str) and payload["id"]:
                state["session_id"] = payload["id"]
            if isinstance(payload.get("cwd"), str):
                state["project"] = payload["cwd"]
            if isinstance(payload.get("model_provider"), str):
                state["provider"] = payload["model_provider"]
            raw_git = payload.get("git")
            git: dict[str, Any] = raw_git if isinstance(raw_git, dict) else {}
            meta = derive_project_metadata(
                cwd=payload.get("cwd"),
                remote_url=git.get("repository_url") or git.get("remote_url"),
                repository=git.get("repository"),
                branch=git.get("branch"),
            )
            started = parse_timestamp(payload.get("timestamp")) or occurred_at
            session_id = self._session_id(state, ctx)
            return LineResult(
                session=SessionContext(session_id, state.get("project"), started, meta)
            )
        if row_type == "turn_context":
            if isinstance(payload.get("model"), str):
                state["model"] = payload["model"]
            if isinstance(payload.get("cwd"), str) and not state.get("project"):
                state["project"] = payload["cwd"]
                meta = derive_project_metadata(cwd=payload.get("cwd"))
                if meta is not None:
                    session_id = self._session_id(state, ctx)
                    return LineResult(
                        session=SessionContext(session_id, state.get("project"), occurred_at, meta)
                    )
            return LineResult()

        session_id = self._session_id(state, ctx)
        context = SessionContext(session_id, state.get("project"), occurred_at)
        if row_type == "response_item":
            record = self._record(payload, session_id, occurred_at, state, ctx)
            if record is None:
                return LineResult()
            return LineResult(records=[record], session=context)
        if row_type == "event_msg" and payload.get("type") == "token_count":
            return self._token_count(payload, state, context, raw_time is not None)
        return LineResult()

    def _record(
        self,
        payload: dict[str, Any],
        session_id: str,
        occurred_at: Any,
        state: dict[str, Any],
        ctx: LineContext,
    ) -> MessageRecord | None:
        item_type = payload.get("type")
        local_id = payload.get("id") if isinstance(payload.get("id"), str) else None
        call_id = payload.get("call_id") if isinstance(payload.get("call_id"), str) else None
        role: Role
        name: str | None = None
        if item_type == "message":
            raw_role = payload.get("role")
            role = raw_role if raw_role in ("user", "assistant") else "system"
            key = f"msg:{local_id or ctx.digest}"
        elif item_type in _TOOL_CALLS:
            role = "tool_call"
            name = _TOOL_CALLS[item_type] or tool_name(payload.get("name"))
            key = f"call:{call_id or local_id or ctx.digest}"
        elif item_type in _TOOL_OUTPUTS:
            role = "tool_result"
            key = f"out:{call_id or local_id or ctx.digest}"
        else:
            return None
        model = state.get("model") if role == "assistant" else None
        return MessageRecord(f"{session_id}|{key}", session_id, role, occurred_at, name, model)

    def _token_count(
        self,
        payload: dict[str, Any],
        state: dict[str, Any],
        context: SessionContext,
        had_timestamp: bool,
    ) -> LineResult:
        info = payload.get("info")
        if not isinstance(info, dict):
            return LineResult()
        total = _usage(info.get("total_token_usage"))
        last = _usage(info.get("last_token_usage"))
        if total is None and last is None:
            return LineResult()
        if context.occurred_at is None:
            raise QuarantineError("invalid_timestamp" if had_timestamp else "missing_identity")
        previous = state.get("last_total")
        if total is not None and previous == total:
            return LineResult(duplicate=True)

        reconciliation: Reconciliation
        if last is not None:
            delta, reconciliation = last, "per_call"
        else:
            assert total is not None
            stepped = _difference(total, previous) if isinstance(previous, dict) else total
            if stepped is None:
                delta, reconciliation = total, "cumulative_reset"
            else:
                delta, reconciliation = stepped, "cumulative_delta"
        if total is not None:
            state["last_total"] = total
            identity = f"total:{_identity(total)}"
        else:
            assert last is not None
            identity = f"last:{context.occurred_at.isoformat()}:{_identity(last)}"

        provider = state.get("provider") if isinstance(state.get("provider"), str) else "openai"
        model = state.get("model") if isinstance(state.get("model"), str) else "unknown"
        return LineResult(
            usage=[
                UsageObservation(
                    identity_scope=context.session_id,
                    identity=identity,
                    session_id=context.session_id,
                    invocation_id=None,
                    occurred_at=context.occurred_at,
                    provider=str(provider),
                    model=str(model),
                    tokens=_tokens(delta),
                    reconciliation=reconciliation,
                )
            ],
            session=context,
        )
