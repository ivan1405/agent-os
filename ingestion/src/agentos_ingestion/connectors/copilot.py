"""GitHub Copilot CLI sessions (`<root>/<session>.jsonl` or `<root>/<session>/events.jsonl`).

The root is Copilot's `session-state` folder. Rows are `{type, data, timestamp, id}`.
`session.start` sets the session and working directory and `session.model_change` the
model; messages, tool requests and tool results become records. `session.usage_record`
receipts carry per-request usage. Sessions without receipts report per-model totals in
`session.shutdown`; those count until the first receipt, after which shutdown totals
repeat what the receipts already recorded and are skipped.
"""

import json
from datetime import datetime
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

PROVIDER = "github-copilot"
_EVENTS_FILE = "events.jsonl"
_COUNTERS = (
    "inputTokens",
    "cacheReadTokens",
    "cacheWriteTokens",
    "outputTokens",
    "reasoningTokens",
)


def _model(value: Any) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    model = value.strip()
    # Copilot writes Claude versions with dots (claude-sonnet-4.5); Anthropic uses dashes.
    return model.replace(".", "-") if model.startswith("claude-") else model


def _counters(usage: Any) -> dict[str, int | None] | None:
    """The receipt counters, or None when the row reports no tokens at all."""
    if not isinstance(usage, dict):
        return None
    try:
        counts = {key: counter(usage.get(key)) for key in _COUNTERS}
    except InvalidUsageError as exc:
        raise QuarantineError("invalid_usage") from exc
    if not any(counts.values()):
        return None
    if counts["cacheWriteTokens"] is None and counts["cacheReadTokens"] is not None:
        counts["cacheWriteTokens"] = 0
    return counts


def _tokens(counts: dict[str, int | None]) -> TokenCounts:
    cache_read, cache_write = counts["cacheReadTokens"], counts["cacheWriteTokens"]
    return TokenCounts(
        # inputTokens includes cache reads and writes.
        input_uncached=split_inclusive_input(counts["inputTokens"], cache_read, cache_write),
        cache_read=cache_read,
        cache_write=cache_write,
        output=counts["outputTokens"],
        reasoning=counts["reasoningTokens"],
    )


def _event_id(obj: dict[str, Any]) -> str | None:
    value = obj.get("id")
    return value if isinstance(value, str) and value else None


class CopilotConnector(JsonlConnector):
    kind: ToolKind = "copilot"

    def matches(self, relative: PurePosixPath) -> bool:
        if relative.suffix != ".jsonl":
            return False
        return len(relative.parts) == 1 or (
            len(relative.parts) == 2 and relative.name == _EVENTS_FILE
        )

    def _session_id(self, state: dict[str, Any], ctx: LineContext) -> str:
        current = state.get("session_id")
        if isinstance(current, str) and current:
            return current
        if ctx.relative.name == _EVENTS_FILE and len(ctx.relative.parts) == 2:
            return ctx.relative.parts[0]
        return ctx.relative.stem

    def normalize(self, obj: dict[str, Any], state: dict[str, Any], ctx: LineContext) -> LineResult:
        event = obj.get("type")
        data = obj.get("data")
        if not isinstance(event, str) or not isinstance(data, dict):
            return LineResult()
        raw_time = obj.get("timestamp")
        occurred_at = parse_timestamp(raw_time)

        if event == "session.start":
            if isinstance(data.get("sessionId"), str) and data["sessionId"]:
                state["session_id"] = data["sessionId"]
            context = data.get("context")
            meta = None
            if isinstance(context, dict):
                if isinstance(context.get("cwd"), str):
                    state["project"] = context["cwd"]
                meta = derive_project_metadata(
                    cwd=context.get("cwd"),
                    git_root=context.get("gitRoot"),
                    repository=context.get("repository"),
                    branch=context.get("branch"),
                )
            session_id = self._session_id(state, ctx)
            return LineResult(
                session=SessionContext(session_id, state.get("project"), occurred_at, meta)
            )
        if event == "session.model_change":
            model = _model(data.get("newModel"))
            if model is not None:
                state["model"] = model
            return LineResult()

        session_id = self._session_id(state, ctx)
        context = SessionContext(session_id, state.get("project"), occurred_at)
        if event == "session.usage_record":
            return self._receipt(obj, data, state, context, raw_time is not None)
        if event == "session.shutdown":
            return self._shutdown(obj, data, state, context, raw_time is not None, ctx)
        records = self._records(event, obj, data, state, session_id, occurred_at, ctx)
        if not records:
            return LineResult()
        return LineResult(records=records, session=context)

    def _records(
        self,
        event: str,
        obj: dict[str, Any],
        data: dict[str, Any],
        state: dict[str, Any],
        session_id: str,
        occurred_at: datetime | None,
        ctx: LineContext,
    ) -> list[MessageRecord]:
        key = _event_id(obj) or ctx.digest
        if event == "user.message":
            source = data.get("source")
            if isinstance(source, str) and source.startswith("skill-"):
                return []
            return [MessageRecord(f"{session_id}|evt:{key}", session_id, "user", occurred_at)]
        if event == "assistant.message":
            model = _model(data.get("model")) or state.get("model")
            records = [
                MessageRecord(
                    f"{session_id}|evt:{key}", session_id, "assistant", occurred_at, None, model
                )
            ]
            requests = data.get("toolRequests")
            for position, request in enumerate(requests if isinstance(requests, list) else []):
                if not isinstance(request, dict) or request.get("name") is None:
                    continue
                call_id = request.get("toolCallId")
                call = call_id if isinstance(call_id, str) and call_id else f"{key}:{position}"
                records.append(
                    MessageRecord(
                        f"{session_id}|call:{call}",
                        session_id,
                        "tool_call",
                        occurred_at,
                        tool_name(request.get("name")),
                    )
                )
            return records
        if event == "tool.execution_complete":
            call_id = data.get("toolCallId")
            call = call_id if isinstance(call_id, str) and call_id else key
            return [
                MessageRecord(f"{session_id}|out:{call}", session_id, "tool_result", occurred_at)
            ]
        return []

    def _usage(
        self,
        identity: str,
        model: str,
        counts: dict[str, int | None],
        context: SessionContext,
    ) -> UsageObservation:
        assert context.occurred_at is not None
        return UsageObservation(
            identity_scope=context.session_id,
            identity=identity,
            session_id=context.session_id,
            invocation_id=None,
            occurred_at=context.occurred_at,
            provider=PROVIDER,
            model=model,
            tokens=_tokens(counts),
            reconciliation="per_call",
        )

    def _receipt(
        self,
        obj: dict[str, Any],
        data: dict[str, Any],
        state: dict[str, Any],
        context: SessionContext,
        had_timestamp: bool,
    ) -> LineResult:
        usage = data.get("usage")
        counts = _counters(usage)
        if counts is None:
            return LineResult()
        if context.occurred_at is None:
            raise QuarantineError("invalid_timestamp" if had_timestamp else "missing_identity")
        state["receipts"] = True
        assert isinstance(usage, dict)
        model = _model(usage.get("model")) or state.get("model") or "unknown"
        event_id = _event_id(obj)
        identity = (
            f"receipt:{event_id}"
            if event_id
            else f"receipt:{context.occurred_at.isoformat()}:"
            + json.dumps(counts, sort_keys=True, separators=(",", ":"))
        )
        return LineResult(
            usage=[self._usage(identity, str(model), counts, context)], session=context
        )

    def _shutdown(
        self,
        obj: dict[str, Any],
        data: dict[str, Any],
        state: dict[str, Any],
        context: SessionContext,
        had_timestamp: bool,
        ctx: LineContext,
    ) -> LineResult:
        metrics = data.get("modelMetrics")
        if state.get("receipts") or not isinstance(metrics, dict):
            return LineResult()
        key = _event_id(obj) or ctx.digest
        usage: list[UsageObservation] = []
        for raw_model in sorted(metrics):
            entry = metrics[raw_model]
            counts = _counters(entry.get("usage") if isinstance(entry, dict) else None)
            if counts is None:
                continue
            if context.occurred_at is None:
                raise QuarantineError("invalid_timestamp" if had_timestamp else "missing_identity")
            model = _model(raw_model) or "unknown"
            usage.append(self._usage(f"shutdown:{key}:{raw_model}", model, counts, context))
        if not usage:
            return LineResult()
        return LineResult(usage=usage, session=context)
