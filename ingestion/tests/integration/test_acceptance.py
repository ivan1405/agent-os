"""Brief section 9 "Ingestion": reimport, partial line, completion, rotation, truncation and
restart give exact unique usage counts; malformed rows are quarantined; nothing private leaks."""

import json
import logging
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine
from sqlalchemy.pool import NullPool

from agentos_ingestion.adapters import queries
from agentos_ingestion.config import Limits, RootConfig

from .support import NORTHWIND, SENTINELS, dump_tables, make_worker, run_import, scalar

pytestmark = pytest.mark.integration
LIMITS = Limits(lines_per_transaction=2, settle_seconds=0)
PROJECT = "-workspace-synthetic-user-ledger"
CODEX_SESSION = "0199a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a5b"


def _claude(uuid: str, message_id: str | None, output: int, seconds: int, **message: Any) -> str:
    body: dict[str, Any] = {"role": "assistant" if message_id else "user"}
    if message_id:
        body |= {
            "id": message_id,
            "model": "claude-sonnet-4-5",
            "usage": {
                "input_tokens": 10,
                "cache_creation_input_tokens": 100,
                "cache_read_input_tokens": 50,
                "output_tokens": output,
            },
        }
    body |= message
    row = {
        "type": "assistant" if message_id else "user",
        "uuid": uuid,
        "sessionId": "c1a0de00-0000-4000-8000-000000000001",
        "cwd": "/workspace/synthetic-user/ledger",
        "timestamp": f"2026-11-02T09:00:{seconds:02d}.000Z",
        "message": body,
    }
    return json.dumps(row) + "\n"


def _count(seconds: int, total: tuple[int, int, int, int], last: bool) -> str:
    def usage(values: tuple[int, int, int, int]) -> dict[str, int]:
        i, c, o, r = values
        return {
            "input_tokens": i,
            "cached_input_tokens": c,
            "output_tokens": o,
            "reasoning_output_tokens": r,
            "total_tokens": i + o,
        }

    info: dict[str, Any] = {"total_token_usage": usage(total)}
    if last:
        info["last_token_usage"] = usage(total) if seconds < 10 else usage((1800, 800, 400, 130))
    return (
        json.dumps(
            {
                "timestamp": f"2026-11-04T10:00:{seconds:02d}Z",
                "type": "event_msg",
                "payload": {"type": "token_count", "info": info},
            }
        )
        + "\n"
    )


L1 = _claude("u1", None, 0, 0, content="SYNTHETIC-PROMPT-ALPHA reconcile")
L2 = _claude("u2", "msg_1", 5, 3, content=[{"type": "text", "text": "SYNTHETIC-OUTPUT-BRAVO"}])
L3 = _claude(
    "u3",
    "msg_1",
    42,
    4,
    content=[
        {
            "type": "tool_use",
            "name": "Bash",
            "input": {"cmd": "SYNTHETIC-TOOLARG-CHARLIE sk-synthetic-DELTA-000"},
        }
    ],
)
L4 = '{"type":"assistant","uuid":"u4","message":{"content":"SYNTHETIC-OUTPUT-BRAVO"\n'
L5 = _claude("u5", "msg_2", 7, 9, content=[])
L6 = _claude("u6", "msg_3", 9, 12, content=[])
L7 = _claude("u7", "msg_4", 11, 20, content=[])
L8 = _claude("u8", "msg_5", 13, 30, content=[])
L9 = _claude("u9", "msg_6", 17, 40, content=[])

C1 = (
    json.dumps(
        {
            "timestamp": "2026-11-04T10:00:00Z",
            "type": "session_meta",
            "payload": {
                "id": CODEX_SESSION,
                "cwd": "/workspace/synthetic-user/ledger",
                "model_provider": "openai",
                "instructions": "SYNTHETIC-PROMPT-ALPHA",
            },
        }
    )
    + "\n"
)
C2 = (
    json.dumps(
        {
            "timestamp": "2026-11-04T10:00:00Z",
            "type": "turn_context",
            "payload": {"model": "gpt-5.1-codex", "cwd": "/workspace/synthetic-user/ledger"},
        }
    )
    + "\n"
)
C3 = (
    json.dumps(
        {
            "timestamp": "2026-11-04T10:00:01Z",
            "type": "response_item",
            "payload": {
                "type": "message",
                "role": "user",
                "content": [{"type": "input_text", "text": "SYNTHETIC-PROMPT-ALPHA"}],
            },
        }
    )
    + "\n"
)
C4 = (
    json.dumps(
        {
            "timestamp": "2026-11-04T10:00:02Z",
            "type": "response_item",
            "payload": {
                "type": "function_call",
                "name": "shell",
                "call_id": "call_1",
                "arguments": "SYNTHETIC-TOOLARG-CHARLIE",
            },
        }
    )
    + "\n"
)
C5 = _count(8, (1200, 200, 300, 120), last=True)
C6 = _count(9, (1200, 200, 300, 120), last=True)
C7 = _count(13, (3000, 1000, 700, 250), last=True)
C8 = _count(25, (4500, 1900, 1000, 300), last=False)


def _counts(run: dict[str, Any]) -> tuple[int, int, int, int]:
    c = run["counts"]
    return c["accepted"], c["duplicate"], c["skipped"], c["failed"]


async def _usage(engine: AsyncEngine, kind: str) -> int:
    return int(
        await scalar(
            engine,
            "SELECT count(*) FROM usage_records WHERE tenant_id = :t AND kind = :k",
            t=NORTHWIND,
            k=kind,
        )
    )


async def _source(engine: AsyncEngine, name: str, kind: str) -> UUID:
    async with engine.begin() as conn:
        row = await queries.create_source(
            conn, NORTHWIND, name=name, kind=kind, root=name, simulated=False, enabled=True,
            poll_interval_seconds=None, created_by="test",
        )  # fmt: skip
    return UUID(str(row.id))


async def test_claude_and_codex_acceptance(
    tmp_path: Path,
    database_url: str,
    caplog: pytest.LogCaptureFixture,
    event_validator: Callable[[dict[str, Any]], None],
) -> None:
    caplog.set_level(logging.DEBUG)
    claude_root, codex_root = tmp_path / "claude", tmp_path / "codex"
    (claude_root / PROJECT).mkdir(parents=True)
    (codex_root / "2026" / "11" / "04").mkdir(parents=True)
    roots = {
        "claude": RootConfig("claude", "claude_code", claude_root),
        "codex": RootConfig("codex", "codex", codex_root),
    }
    live = claude_root / PROJECT / "s1.jsonl"
    rollout = (
        codex_root / "2026" / "11" / "04" / f"rollout-2026-11-04T10-00-00-{CODEX_SESSION}.jsonl"
    )
    live.write_text(L1 + L2 + L3 + L4 + L5 + L6)
    rollout.write_text(C1 + C2 + C3 + C4 + C5 + C6 + C7 + C8[:40])

    engine = create_async_engine(database_url, poolclass=NullPool)
    worker = make_worker(engine, roots, LIMITS)
    claude, codex = (
        await _source(engine, "claude", "claude_code"),
        await _source(engine, "codex", "codex"),
    )

    # First import: streaming snapshots of msg_1 merge across a transaction boundary.
    first = await run_import(worker, engine, NORTHWIND, claude)
    assert (_counts(first), first["usage_recorded"], first["status"]) == (
        (5, 0, 0, 1),
        3,
        "succeeded",
    )
    assert await _usage(engine, "claude_code") == 3
    assert (
        await scalar(engine, "SELECT output FROM usage_records WHERE invocation_id = 'msg_1'") == 42
    )
    assert await scalar(engine, "SELECT count(*) FROM quarantine WHERE code = 'invalid_json'") == 1

    # Reimport the same files: incremental skips them, rescan finds only duplicates.
    again = await run_import(worker, engine, NORTHWIND, claude)
    assert (_counts(again), again["files"]["read"], again["usage_recorded"]) == ((0, 0, 0, 0), 0, 0)
    rescan = await run_import(worker, engine, NORTHWIND, claude, "rescan")
    assert (_counts(rescan), rescan["usage_recorded"]) == ((0, 5, 0, 1), 0)
    assert await _usage(engine, "claude_code") == 3
    assert (
        await scalar(engine, "SELECT output FROM usage_records WHERE invocation_id = 'msg_1'") == 42
    )
    assert await scalar(engine, "SELECT seen_count FROM quarantine") == 2

    # Append a partial line: nothing new until it is complete.
    with live.open("a") as handle:
        handle.write(L7[:30])
    partial = await run_import(worker, engine, NORTHWIND, claude)
    assert (_counts(partial), partial["usage_recorded"]) == ((0, 0, 0, 0), 0)
    async with engine.connect() as conn:
        status = await queries.source_view(
            conn, NORTHWIND, await queries.get_source_row(conn, NORTHWIND, claude)
        )
    assert status["status"]["pending_bytes"] == 30
    with live.open("a") as handle:
        handle.write(L7[30:])
    completed = await run_import(worker, engine, NORTHWIND, claude)
    assert (_counts(completed), completed["usage_recorded"]) == ((1, 0, 0, 0), 1)
    assert await _usage(engine, "claude_code") == 4

    # Rotate: the old file is archived under a new name, a new file overlaps its last line.
    os.rename(live, claude_root / PROJECT / "s1-archived.jsonl")
    live.write_text(L7 + L8)
    rotated = await run_import(worker, engine, NORTHWIND, claude)
    assert (_counts(rotated), rotated["files"]["rotated"], rotated["usage_recorded"]) == (
        (1, 7, 0, 1),
        1,
        1,
    )
    assert await _usage(engine, "claude_code") == 5

    # Truncate in place: same inode, shorter content, new generation.
    with live.open("w") as handle:
        handle.write(L9)
    truncated = await run_import(worker, engine, NORTHWIND, claude)
    assert (_counts(truncated), truncated["files"]["rotated"]) == ((1, 0, 0, 0), 1)
    assert await _usage(engine, "claude_code") == 6

    # Codex: repeated cumulative snapshot is a duplicate; the last line is still partial.
    first_codex = await run_import(worker, engine, NORTHWIND, codex)
    assert (_counts(first_codex), first_codex["usage_recorded"]) == ((4, 1, 2, 0), 2)

    # Restart: a new engine and worker resume from stored checkpoints and parser state.
    await engine.dispose()
    engine = create_async_engine(database_url, poolclass=NullPool)
    worker = make_worker(engine, roots, LIMITS)
    with rollout.open("a") as handle:
        handle.write(C8[40:])
    resumed = await run_import(worker, engine, NORTHWIND, codex)
    assert (_counts(resumed), resumed["usage_recorded"]) == ((1, 0, 0, 0), 1)
    async with engine.connect() as conn:
        rows = (await conn.execute(text(
            "SELECT input_uncached, cache_read, cache_write, output, reasoning, reconciliation"
            " FROM usage_records WHERE kind = 'codex' ORDER BY occurred_at"
        ))).all()  # fmt: skip
    assert [tuple(row) for row in rows] == [
        (1000, 200, 0, 300, 120, "per_call"),
        (1000, 800, 0, 400, 130, "per_call"),
        (600, 900, 0, 300, 50, "cumulative_delta"),
    ]
    idle = await run_import(worker, engine, NORTHWIND, claude)
    assert _counts(idle) == (0, 0, 0, 0)
    full = await run_import(worker, engine, NORTHWIND, claude, "rescan")
    assert (_counts(full), full["usage_recorded"]) == ((0, 7, 0, 1), 0)
    full_codex = await run_import(worker, engine, NORTHWIND, codex, "rescan")
    assert (_counts(full_codex), full_codex["usage_recorded"]) == ((0, 6, 2, 0), 0)
    assert (await _usage(engine, "claude_code"), await _usage(engine, "codex")) == (6, 3)
    assert await scalar(engine, "SELECT count(*) FROM quarantine") == 2

    # One usage.recorded per unique usage, each valid against the shared event schema.
    events = await scalar(engine, "SELECT json_agg(payload) FROM event_outbox")
    by_type: dict[str, list[dict[str, Any]]] = {}
    for event in events:
        event_validator(event)
        assert event["tenant_id"] == str(NORTHWIND)
        by_type.setdefault(event["type"], []).append(event)
    usage_ids = [event["data"]["usage_id"] for event in by_type["usage.recorded"]]
    assert (len(usage_ids), len(set(usage_ids))) == (9, 9)
    assert {e["data"]["session_id"] for e in by_type["session.imported"]} == {
        "c1a0de00-0000-4000-8000-000000000001",
        CODEX_SESSION,
    }

    # Privacy: no prompts, outputs, tool arguments, secrets or raw paths anywhere.
    stored = await dump_tables(engine)
    logs = "\n".join(f"{r.getMessage()} {r.__dict__.get('fields', '')}" for r in caplog.records)
    for text_blob in (stored, logs):
        for sentinel in (*SENTINELS, str(tmp_path)):
            assert sentinel not in text_blob
    # Both Claude and Codex ran in a directory named "ledger"; derived name is shown without raw path.
    labels = sorted({e["data"].get("project_label", "") for e in by_type["session.imported"]})
    assert labels == ["ledger"]
    # parser_state must never persist raw cwd paths under "project".
    assert (
        await scalar(engine, "SELECT count(*) FROM source_files WHERE parser_state ? 'project'")
        == 0
    )
    await engine.dispose()


async def test_codex_usage_without_cache_counts_is_published_with_nulls(
    tmp_path: Path,
    database_url: str,
    event_validator: Callable[[dict[str, Any]], None],
) -> None:
    session = "0199a1b2-c3d4-7e5f-8a9b-0c1d2e3f4a6c"
    day = tmp_path / "codex" / "2026" / "11" / "05"
    day.mkdir(parents=True)
    usage = {
        "input_tokens": 1000,
        "output_tokens": 250,
        "reasoning_output_tokens": 40,
        "total_tokens": 1250,
    }
    rows = [
        {
            "timestamp": "2026-11-05T09:00:00Z",
            "type": "session_meta",
            "payload": {"id": session, "cwd": "/workspace/synthetic", "model_provider": "openai"},
        },
        {
            "timestamp": "2026-11-05T09:00:01Z",
            "type": "turn_context",
            "payload": {"model": "gpt-5-codex"},
        },
        {
            "timestamp": "2026-11-05T09:00:05Z",
            "type": "event_msg",
            "payload": {
                "type": "token_count",
                "info": {"total_token_usage": usage, "last_token_usage": usage},
            },
        },
    ]
    (day / f"rollout-2026-11-05T09-00-00-{session}.jsonl").write_text(
        "".join(json.dumps(row) + "\n" for row in rows)
    )
    engine = create_async_engine(database_url, poolclass=NullPool)
    worker = make_worker(
        engine, {"codex": RootConfig("codex", "codex", tmp_path / "codex")}, LIMITS
    )
    run = await run_import(worker, engine, NORTHWIND, await _source(engine, "codex", "codex"))
    assert (_counts(run), run["usage_recorded"]) == ((1, 0, 2, 0), 1)

    events = await scalar(engine, "SELECT json_agg(payload) FROM event_outbox")
    published = [event for event in events if event["type"] == "usage.recorded"]
    for event in published:
        event_validator(event)
    assert [
        (e["data"]["provider"], e["data"]["tokens"], e["data"]["missing_categories"])
        for e in published
    ] == [
        (
            "openai",
            {
                "input_uncached": None,
                "cache_read": None,
                "cache_write": None,
                "output": 250,
                "reasoning": 40,
            },
            ["input_uncached", "cache_read", "cache_write"],
        )
    ]
    assert await scalar(engine, "SELECT bool_or(confirmed) FROM usage_records") is False
    await engine.dispose()
