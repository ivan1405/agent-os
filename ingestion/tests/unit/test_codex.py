from pathlib import PurePosixPath
from typing import Any

import pytest

from agentos_ingestion.application.ports import LineContext
from agentos_ingestion.connectors.codex import CodexConnector
from agentos_ingestion.domain.diagnostics import QuarantineError
from agentos_ingestion.domain.tokens import TokenCounts

SESSION = "0199a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"
CTX = LineContext(
    PurePosixPath(f"2026/11/04/rollout-2026-11-04T10-00-00-{SESSION}.jsonl"), "fil_1", "e" * 16
)
connector = CodexConnector()


def _usage(i: int, c: int, o: int, r: int) -> dict[str, int]:
    return {
        "input_tokens": i,
        "cached_input_tokens": c,
        "output_tokens": o,
        "reasoning_output_tokens": r,
        "total_tokens": i + o,
    }


def _count(ts: str, total: dict[str, int] | None, last: dict[str, int] | None) -> dict[str, Any]:
    info: dict[str, Any] = {}
    if total is not None:
        info["total_token_usage"] = total
    if last is not None:
        info["last_token_usage"] = last
    return {"timestamp": ts, "type": "event_msg", "payload": {"type": "token_count", "info": info}}


def _context(state: dict[str, Any]) -> None:
    connector.normalize(
        {
            "timestamp": "2026-11-04T10:00:00Z",
            "type": "session_meta",
            "payload": {"id": "sess-x", "cwd": "/w/p", "model_provider": "azure"},
        },
        state,
        CTX,
    )
    connector.normalize(
        {
            "timestamp": "2026-11-04T10:00:00Z",
            "type": "turn_context",
            "payload": {"model": "gpt-5.1-codex"},
        },
        state,
        CTX,
    )


def test_token_counts_become_per_call_usage_and_repeats_are_duplicates() -> None:
    state: dict[str, Any] = {}
    _context(state)
    first = connector.normalize(
        _count("2026-11-04T10:00:08Z", _usage(1200, 200, 300, 120), _usage(1200, 200, 300, 120)),
        state,
        CTX,
    )
    repeat = connector.normalize(
        _count("2026-11-04T10:00:09Z", _usage(1200, 200, 300, 120), _usage(1200, 200, 300, 120)),
        state,
        CTX,
    )
    second = connector.normalize(
        _count("2026-11-04T10:00:13Z", _usage(3000, 1000, 700, 250), _usage(1800, 800, 400, 130)),
        state,
        CTX,
    )
    assert first.usage[0].tokens == TokenCounts(1000, 200, 0, 300, 120)
    assert (first.usage[0].provider, first.usage[0].model, first.usage[0].session_id) == (
        "azure",
        "gpt-5.1-codex",
        "sess-x",
    )
    assert first.usage[0].reconciliation == "per_call"
    assert (repeat.duplicate, repeat.usage) == (True, [])
    assert second.usage[0].tokens == TokenCounts(1000, 800, 0, 400, 130)
    assert first.usage[0].identity != second.usage[0].identity
    assert first.usage[0].identity_scope == "sess-x"


def test_cumulative_only_counts_are_reconciled_into_deltas() -> None:
    state: dict[str, Any] = {}
    _context(state)
    connector.normalize(
        _count("2026-11-04T10:00:13Z", _usage(3000, 1000, 700, 250), None), state, CTX
    )
    step = connector.normalize(
        _count("2026-11-04T10:00:25Z", _usage(4500, 1900, 1000, 300), None), state, CTX
    )
    assert step.usage[0].tokens == TokenCounts(600, 900, 0, 300, 50)
    assert step.usage[0].reconciliation == "cumulative_delta"
    reset = connector.normalize(
        _count("2026-11-04T11:00:00Z", _usage(100, 0, 20, 0), None), state, CTX
    )
    assert reset.usage[0].tokens == TokenCounts(100, 0, 0, 20, 0)
    assert reset.usage[0].reconciliation == "cumulative_reset"


def test_counts_without_cache_counters_leave_cache_and_uncached_input_null() -> None:
    state: dict[str, Any] = {}
    _context(state)
    no_cache = {
        "input_tokens": 1000,
        "output_tokens": 250,
        "reasoning_output_tokens": 40,
        "total_tokens": 1250,
    }
    step = connector.normalize(_count("2026-11-04T10:00:08Z", no_cache, no_cache), state, CTX)
    assert step.usage[0].tokens == TokenCounts(None, None, None, 250, 40)
    assert step.usage[0].tokens.missing_categories == [
        "input_uncached",
        "cache_read",
        "cache_write",
    ]
    # Same usage id as before cache write stayed unknown, so a rescan does not duplicate it.
    assert step.usage[0].identity == (
        'total:{"cache_write_input_tokens":0,"cached_input_tokens":null,"input_tokens":1000,'
        '"output_tokens":250,"reasoning_output_tokens":40,"total_tokens":1250}'
    )


def test_resumed_state_continues_the_cumulative_baseline() -> None:
    state: dict[str, Any] = {}
    _context(state)
    connector.normalize(
        _count("2026-11-04T10:00:13Z", _usage(3000, 1000, 700, 250), None), state, CTX
    )
    restored = connector.checkpoint(state)
    step = connector.normalize(
        _count("2026-11-04T10:00:25Z", _usage(4500, 1900, 1000, 300), None), restored, CTX
    )
    assert step.usage[0].tokens == TokenCounts(600, 900, 0, 300, 50)


def test_response_items_become_metadata_records() -> None:
    state: dict[str, Any] = {}
    _context(state)
    rows = [
        {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "private"}]},
        {"type": "message", "role": "assistant", "id": "m-1", "content": []},
        {
            "type": "function_call",
            "name": "shell",
            "call_id": "c-1",
            "arguments": '{"cmd":"secret"}',
        },
        {"type": "function_call_output", "call_id": "c-1", "output": "private output"},
        {"type": "local_shell_call", "call_id": "c-2", "action": {"command": ["ls"]}},
        {"type": "reasoning", "encrypted_content": "zzz"},
    ]
    results = [
        connector.normalize(
            {"timestamp": "2026-11-04T10:00:01Z", "type": "response_item", "payload": p}, state, CTX
        )
        for p in rows
    ]
    records = [
        (r.records[0].role, r.records[0].record_key, r.records[0].tool_name) for r in results[:5]
    ]
    assert records == [
        ("user", "sess-x|msg:" + "e" * 16, None),
        ("assistant", "sess-x|msg:m-1", None),
        ("tool_call", "sess-x|call:c-1", "shell"),
        ("tool_result", "sess-x|out:c-1", None),
        ("tool_call", "sess-x|call:c-2", "local_shell"),
    ]
    assert results[1].records[0].model == "gpt-5.1-codex"
    assert results[5].empty
    assert "private" not in repr(results) and "secret" not in repr(results)


def test_session_meta_extracts_git_metadata_and_checkpoint_omits_raw_cwd() -> None:
    state: dict[str, Any] = {}
    result = connector.normalize(
        {
            "timestamp": "2026-11-04T10:00:00Z",
            "type": "session_meta",
            "payload": {
                "id": "sess-git",
                "cwd": "/Users/alice/repos/agent-os",
                "git": {
                    "repository_url": "https://github.com/ivan1405/agent-os.git",
                    "branch": "main",
                },
            },
        },
        state,
        CTX,
    )
    assert result.session is not None
    assert result.session.project_meta is not None
    assert result.session.project_meta.display_name == "agent-os"
    assert result.session.project_meta.repository == "ivan1405/agent-os"
    assert result.session.project_meta.remote_host == "github.com"
    assert result.session.project_meta.branch == "main"
    checkpoint = connector.checkpoint(state)
    assert "project" not in checkpoint
    assert "/Users/alice" not in repr(checkpoint)


def test_without_session_meta_the_session_comes_from_the_file_name() -> None:
    result = connector.normalize(_count("2026-11-04T10:00:08Z", None, _usage(10, 0, 5, 0)), {}, CTX)
    assert (result.usage[0].session_id, result.usage[0].model, result.usage[0].provider) == (
        SESSION,
        "unknown",
        "openai",
    )


def test_null_info_and_unknown_rows_are_skipped_and_bad_counts_quarantined() -> None:
    state: dict[str, Any] = {}
    null_info = {
        "timestamp": "2026-11-04T10:00:02Z",
        "type": "event_msg",
        "payload": {"type": "token_count", "info": None},
    }
    assert connector.normalize(null_info, state, CTX).empty
    assert connector.normalize({"type": "compacted", "payload": {}}, state, CTX).empty
    assert connector.normalize({"type": "new_kind", "payload": {"x": 1}}, state, CTX).empty
    assert connector.normalize({"type": "event_msg", "payload": "text"}, state, CTX).empty
    with pytest.raises(QuarantineError) as raised:
        connector.normalize(_count("2026-11-04T10:00:08Z", None, {"input_tokens": -5}), state, CTX)
    assert raised.value.code == "invalid_usage"
    with pytest.raises(QuarantineError) as untimed:
        connector.normalize(
            {**_count("x", None, _usage(1, 0, 1, 0)), "timestamp": "not-a-time"}, state, CTX
        )
    assert untimed.value.code == "invalid_timestamp"


def test_only_rollout_files_match() -> None:
    assert connector.matches(PurePosixPath("2026/11/04/rollout-a.jsonl")) is True
    assert connector.matches(PurePosixPath("2026/11/04/history.jsonl")) is False
