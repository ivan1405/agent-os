from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

import pytest

from agentos_ingestion.application.ports import LineContext
from agentos_ingestion.connectors.claude_code import ClaudeCodeConnector
from agentos_ingestion.domain.diagnostics import QuarantineError
from agentos_ingestion.domain.tokens import TokenCounts

CTX = LineContext(PurePosixPath("-workspace-demo/abc.jsonl"), "fil_0", "d" * 16)
connector = ClaudeCodeConnector()


def _assistant(
    content: list[dict[str, Any]], usage: dict[str, Any] | None, **extra: Any
) -> dict[str, Any]:
    message: dict[str, Any] = {"id": "msg_1", "model": "claude-sonnet-4-5", "content": content}
    if usage is not None:
        message["usage"] = usage
    return {
        "type": "assistant",
        "uuid": "u-1",
        "sessionId": "s-1",
        "timestamp": "2026-11-02T09:00:03.500Z",
        "message": message,
        **extra,
    }


def test_assistant_usage_maps_to_separate_categories_and_message_identity() -> None:
    row = _assistant(
        [{"type": "text", "text": "secret answer"}],
        {
            "input_tokens": 10,
            "cache_creation_input_tokens": 500,
            "cache_read_input_tokens": 7,
            "output_tokens": 42,
        },
        requestId="req_1",
    )
    result = connector.normalize(row, {}, CTX)
    record = result.records[0]
    assert (record.record_key, record.session_id, record.role, record.model) == (
        "u-1",
        "s-1",
        "assistant",
        "claude-sonnet-4-5",
    )
    assert record.occurred_at == datetime(2026, 11, 2, 9, 0, 3, 500000, tzinfo=UTC)
    usage = result.usage[0]
    assert (usage.identity_scope, usage.identity, usage.invocation_id, usage.provider) == (
        "",
        "msg:msg_1",
        "msg_1",
        "anthropic",
    )
    assert usage.tokens == TokenCounts(10, 7, 500, 42, None)
    assert usage.open is True
    assert result.session is not None
    assert (result.session.session_id, result.session.project) == ("s-1", "-workspace-demo")


def test_missing_cache_counters_stay_missing() -> None:
    result = connector.normalize(_assistant([], {"input_tokens": 6, "output_tokens": 15}), {}, CTX)
    assert result.usage[0].tokens == TokenCounts(6, None, None, 15, None)


def test_tool_use_and_tool_result_become_roles_without_content() -> None:
    call = connector.normalize(
        _assistant([{"type": "tool_use", "name": "Bash", "input": {"command": "rm -rf"}}], None),
        {},
        CTX,
    )
    assert (call.records[0].role, call.records[0].tool_name) == ("tool_call", "Bash")
    assert call.usage == []
    result = connector.normalize(
        {
            "type": "user",
            "uuid": "u-2",
            "sessionId": "s-1",
            "message": {"content": [{"type": "tool_result", "content": "private output"}]},
        },
        {},
        CTX,
    )
    assert result.records[0].role == "tool_result"
    assert "private" not in repr(result) and "rm -rf" not in repr(call)


def test_synthetic_error_reply_is_a_record_but_not_usage() -> None:
    row = _assistant([], {"input_tokens": 0, "output_tokens": 0})
    row["message"]["model"] = "<synthetic>"
    result = connector.normalize(row, {}, CTX)
    assert (len(result.records), result.records[0].model, result.usage) == (1, None, [])


def test_unknown_record_types_are_skipped() -> None:
    for kind in ("summary", "system", "file-history-snapshot", "progress", "brand-new-type"):
        assert connector.normalize({"type": kind, "uuid": "x"}, {}, CTX).empty


def test_missing_session_and_uuid_fall_back_to_file_and_line_digest() -> None:
    row = _assistant([], None)
    del row["sessionId"], row["uuid"]
    record = connector.normalize(row, {}, CTX).records[0]
    assert (record.session_id, record.record_key) == ("abc", "digest:" + "d" * 16)


@pytest.mark.parametrize(
    ("row", "code"),
    [
        (_assistant([], {"input_tokens": 3, "output_tokens": -3}), "invalid_usage"),
        (_assistant([], {"input_tokens": "many"}), "invalid_usage"),
        ({**_assistant([], None), "timestamp": "yesterday"}, "invalid_timestamp"),
        ({**_assistant([], {"output_tokens": 3}), "timestamp": None}, "invalid_timestamp"),
    ],
)
def test_bad_rows_are_quarantined(row: dict[str, Any], code: str) -> None:
    with pytest.raises(QuarantineError) as raised:
        connector.normalize(row, {}, CTX)
    assert raised.value.code == code


def test_only_jsonl_files_match() -> None:
    assert connector.matches(PurePosixPath("p/s.jsonl")) is True
    assert connector.matches(PurePosixPath("p/s.jsonl.1")) is False
    assert connector.matches(PurePosixPath("p/s.json")) is False


def test_derives_project_name_and_branch_from_cwd_and_git_branch() -> None:
    row = {
        **_assistant([], None),
        "cwd": "/Users/alice/repos/agent-os",
        "gitBranch": "feat/projects",
    }
    state: dict[str, Any] = {}
    result = connector.normalize(row, state, CTX)
    assert result.session is not None
    assert result.session.project_meta is not None
    assert result.session.project_meta.display_name == "agent-os"
    assert result.session.project_meta.branch == "feat/projects"
    assert "/Users/alice" not in repr(result.session.project_meta)
    assert connector.checkpoint(state) == {}
