from pathlib import PurePosixPath
from typing import Any

import pytest

from agentos_ingestion.application.ports import LineContext
from agentos_ingestion.connectors.copilot import CopilotConnector
from agentos_ingestion.domain.diagnostics import QuarantineError
from agentos_ingestion.domain.tokens import TokenCounts

SESSION = "0e4ba1a2-6f43-4c47-9c35-4d1f2c3b8a10"
CTX = LineContext(PurePosixPath(f"{SESSION}/events.jsonl"), "fil_1", "d" * 16)
connector = CopilotConnector()


def _row(
    kind: str, data: dict[str, Any], ts: str | None = "2026-12-18T10:00:00Z", **extra: Any
) -> dict[str, Any]:
    row: dict[str, Any] = {"type": kind, "data": data, **extra}
    if ts is not None:
        row["timestamp"] = ts
    return row


def _receipt(event_id: str, **usage: Any) -> dict[str, Any]:
    return _row("session.usage_record", {"usage": usage}, id=event_id)


@pytest.mark.parametrize(
    ("path", "expected"),
    [
        (f"{SESSION}.jsonl", True),
        (f"{SESSION}/events.jsonl", True),
        (f"{SESSION}/workspace.yaml", False),
        (f"{SESSION}/checkpoints.jsonl", False),
        (f"a/{SESSION}/events.jsonl", False),
    ],
)
def test_only_session_files_are_discovered(path: str, expected: bool) -> None:
    assert connector.matches(PurePosixPath(path)) is expected


def test_session_start_sets_the_session_and_project_and_messages_keep_no_text() -> None:
    state: dict[str, Any] = {}
    start = connector.normalize(
        _row("session.start", {"sessionId": "sess-1", "context": {"cwd": "/w/app"}}), state, CTX
    )
    assert start.session is not None
    assert (start.session.session_id, start.session.project) == ("sess-1", "/w/app")

    connector.normalize(_row("session.model_change", {"newModel": "claude-sonnet-4.5"}), state, CTX)
    user = connector.normalize(
        _row("user.message", {"content": "secret prompt"}, id="e1"), state, CTX
    )
    skill = connector.normalize(
        _row("user.message", {"content": "<skill-context>", "source": "skill-x"}, id="e2"),
        state,
        CTX,
    )
    reply = connector.normalize(
        _row(
            "assistant.message",
            {
                "content": "secret answer",
                "toolRequests": [
                    {"toolCallId": "tc-1", "name": "view", "arguments": '{"path":"/etc"}'}
                ],
            },
            id="e3",
        ),
        state,
        CTX,
    )
    done = connector.normalize(
        _row("tool.execution_complete", {"toolCallId": "tc-1", "result": "secret output"}, id="e4"),
        state,
        CTX,
    )

    assert skill.empty
    records = [*user.records, *reply.records, *done.records]
    assert [(r.record_key, r.role, r.tool_name, r.model) for r in records] == [
        ("sess-1|evt:e1", "user", None, None),
        ("sess-1|evt:e3", "assistant", None, "claude-sonnet-4-5"),
        ("sess-1|call:tc-1", "tool_call", "view", None),
        ("sess-1|out:tc-1", "tool_result", None, None),
    ]
    assert "secret" not in repr(records)


def test_receipts_are_per_call_usage_with_cache_split_out_of_input() -> None:
    state: dict[str, Any] = {}
    result = connector.normalize(
        _receipt(
            "r1",
            model="gpt-5.1",
            inputTokens=1200,
            cacheReadTokens=800,
            cacheWriteTokens=100,
            outputTokens=90,
            reasoningTokens=40,
        ),
        state,
        CTX,
    )
    (usage,) = result.usage
    assert (
        usage.session_id,
        usage.identity,
        usage.provider,
        usage.model,
        usage.reconciliation,
    ) == (
        SESSION,
        "receipt:r1",
        "github-copilot",
        "gpt-5.1",
        "per_call",
    )
    assert usage.tokens == TokenCounts(300, 800, 100, 90, 40)


def test_shutdown_totals_count_only_before_the_first_receipt() -> None:
    state: dict[str, Any] = {}
    metrics = {
        "modelMetrics": {
            "claude-sonnet-4.5": {
                "usage": {"inputTokens": 500, "cacheReadTokens": 200, "outputTokens": 50}
            },
            "gpt-5.1": {"usage": {"inputTokens": 0, "outputTokens": 0}},
        }
    }
    first = connector.normalize(_row("session.shutdown", metrics, id="s1"), state, CTX)
    assert [(u.identity, u.model, u.tokens) for u in first.usage] == [
        ("shutdown:s1:claude-sonnet-4.5", "claude-sonnet-4-5", TokenCounts(300, 200, 0, 50, None))
    ]

    connector.normalize(
        _receipt("r1", model="gpt-5.1", inputTokens=10, cacheReadTokens=0, outputTokens=5),
        state,
        CTX,
    )
    assert connector.normalize(_row("session.shutdown", metrics, id="s2"), state, CTX).empty
    assert connector.checkpoint(state)["receipts"] is True


def test_missing_cache_reads_leave_uncached_input_unknown() -> None:
    (usage,) = connector.normalize(
        _receipt("r1", model="m", inputTokens=10, outputTokens=2), {}, CTX
    ).usage
    assert usage.tokens == TokenCounts(None, None, None, 2, None)


@pytest.mark.parametrize(
    ("row", "code"),
    [
        (_receipt("r1", model="m", inputTokens=-1, outputTokens=1), "invalid_usage"),
        (
            _row(
                "session.usage_record",
                {"usage": {"inputTokens": 1, "cacheReadTokens": 0}},
                ts="nope",
            ),
            "invalid_timestamp",
        ),
        (
            _row(
                "session.usage_record", {"usage": {"inputTokens": 1, "cacheReadTokens": 0}}, ts=None
            ),
            "missing_identity",
        ),
    ],
)
def test_unusable_usage_is_quarantined(row: dict[str, Any], code: str) -> None:
    with pytest.raises(QuarantineError) as caught:
        connector.normalize(row, {}, CTX)
    assert caught.value.code == code


def test_session_start_extracts_metadata_and_checkpoint_omits_raw_cwd() -> None:
    state: dict[str, Any] = {}
    result = connector.normalize(
        _row(
            "session.start",
            {
                "sessionId": "cop-meta",
                "context": {
                    "cwd": "/Users/alice/repos/agent-os",
                    "repository": "ivan1405/agent-os",
                    "branch": "feat/projects",
                },
            },
        ),
        state,
        CTX,
    )
    assert result.session is not None
    assert result.session.project_meta is not None
    assert result.session.project_meta.display_name == "agent-os"
    assert result.session.project_meta.repository == "ivan1405/agent-os"
    assert result.session.project_meta.branch == "feat/projects"
    checkpoint = connector.checkpoint(state)
    assert "project" not in checkpoint
    assert "/Users/alice" not in repr(checkpoint)


def test_flat_session_files_fall_back_to_the_file_name_and_unknown_rows_are_skipped() -> None:
    flat = LineContext(PurePosixPath(f"{SESSION}.jsonl"), "fil_2", "f" * 16)
    reply = connector.normalize(_row("assistant.message", {"content": "x"}, id="e1"), {}, flat)
    assert [r.session_id for r in reply.records] == [SESSION]
    assert connector.normalize(_row("assistant.reasoning", {"content": "x"}), {}, flat).empty
    assert connector.normalize({"type": "user.message", "data": "x"}, {}, flat).empty
