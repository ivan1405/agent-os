"""Copilot CLI session-state folders, imported end to end from a real directory."""

import json
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_ingestion.config import RootConfig

from .support import NORTHWIND, make_worker, run_import, scalar

pytestmark = pytest.mark.integration
SESSION = "0e4ba1a2-6f43-4c47-9c35-4d1f2c3b8a10"
LEGACY = "7c1d2e3f-4a5b-4c6d-8e7f-9a0b1c2d3e4f"


def _line(kind: str, data: dict[str, Any], ts: str, event_id: str) -> str:
    return json.dumps({"type": kind, "data": data, "timestamp": ts, "id": event_id}) + "\n"


def _receipt(event_id: str, ts: str, inp: int, read: int, out: int) -> str:
    usage = {"model": "claude-sonnet-4.5", "inputTokens": inp, "cacheReadTokens": read,
             "cacheWriteTokens": 0, "outputTokens": out}  # fmt: skip
    return _line("session.usage_record", {"usage": usage}, ts, event_id)


def _session_state(root: Path) -> Path:
    events = root / SESSION / "events.jsonl"
    events.parent.mkdir()
    (root / SESSION / "workspace.yaml").write_text("name: private\n")
    events.write_text(
        _line("session.start", {"sessionId": SESSION, "context": {"cwd": "/w/app"}}, "2026-12-18T10:00:00Z", "a")
        + _line("user.message", {"content": "private prompt"}, "2026-12-18T10:00:01Z", "b")
        + _line("assistant.message", {"content": "", "toolRequests": [{"toolCallId": "t1", "name": "view"}]}, "2026-12-18T10:00:02Z", "c")
        + _line("tool.execution_complete", {"toolCallId": "t1", "result": "private"}, "2026-12-18T10:00:03Z", "d")
        + _receipt("r1", "2026-12-18T10:00:04Z", 1000, 600, 80)
    )  # fmt: skip
    (root / f"{LEGACY}.jsonl").write_text(
        _line("session.start", {"sessionId": LEGACY}, "2026-11-01T09:00:00Z", "a")
        + _line("user.message", {"content": "older"}, "2026-11-01T09:00:01Z", "b")
        + _line("session.shutdown", {"modelMetrics": {
            "gpt-5": {"usage": {"inputTokens": 400, "cacheReadTokens": 100, "outputTokens": 30}},
            "claude-opus-4.5": {"usage": {"inputTokens": 50, "cacheReadTokens": 0, "outputTokens": 5}},
        }}, "2026-11-01T09:05:00Z", "c")
    )  # fmt: skip
    return events


async def _usage(engine: AsyncEngine) -> list[tuple[Any, ...]]:
    async with engine.connect() as conn:
        rows = await conn.execute(
            text(
                "SELECT session_id, provider, model, input_uncached, cache_read, cache_write, output"
                " FROM usage_records ORDER BY session_id, model"
            )
        )
        return [tuple(row) for row in rows]


async def test_a_copilot_session_state_folder_imports_sessions_and_usage_once(
    engine: AsyncEngine, tmp_path: Path
) -> None:
    events = _session_state(tmp_path)
    root = RootConfig("copilot", "copilot", tmp_path, frozenset({NORTHWIND}))
    worker = make_worker(engine, {root.name: root}, sources_for=(root,))
    assert await worker.run_once() is not None
    source_id = await scalar(engine, "SELECT id FROM sources")

    assert await scalar(engine, "SELECT status FROM import_runs") == "succeeded"
    assert await scalar(engine, "SELECT count(*) FROM source_files") == 2
    assert await scalar(
        engine, "SELECT string_agg(session_id, ',' ORDER BY session_id) FROM sessions"
    ) == (f"{SESSION},{LEGACY}")
    assert await _usage(engine) == [
        (SESSION, "github-copilot", "claude-sonnet-4-5", 400, 600, 0, 80),
        (LEGACY, "github-copilot", "claude-opus-4-5", 50, 0, 0, 5),
        (LEGACY, "github-copilot", "gpt-5", 300, 100, 0, 30),
    ]
    dumped = json.dumps([list(map(str, row)) for row in await _usage(engine)])
    assert "private" not in dumped

    with events.open("a") as handle:
        handle.write(_receipt("r2", "2026-12-18T10:01:00Z", 500, 400, 20)[:-20])
    partial = await run_import(worker, engine, NORTHWIND, source_id)
    assert (partial["status"], partial["usage_recorded"]) == ("succeeded", 0)

    with events.open("a") as handle:
        handle.write(_receipt("r2", "2026-12-18T10:01:00Z", 500, 400, 20)[-20:])
    completed = await run_import(worker, engine, NORTHWIND, source_id)
    assert (completed["status"], completed["usage_recorded"]) == ("succeeded", 1)

    rescan = await run_import(worker, engine, NORTHWIND, source_id, "rescan")
    assert (rescan["status"], rescan["usage_recorded"]) == ("succeeded", 0)
    assert await scalar(engine, "SELECT count(*) FROM usage_records") == 4
    assert await scalar(engine, "SELECT sum(output) FROM usage_records") == 135
