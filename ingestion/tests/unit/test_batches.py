from uuid import UUID

from agentos_ingestion.application.batches import NormalizedBatch, batch_items
from agentos_ingestion.domain.tokens import TokenCounts

SOURCE = UUID("3e1f0000-0000-4000-8000-000000000001")


def test_valid_items_normalize_and_invalid_items_are_rejected_individually() -> None:
    batch = NormalizedBatch.model_validate(
        {
            "schema_version": 1,
            "source_id": str(SOURCE),
            "sessions": [
                {"kind": "codex", "session_id": "s-1", "project": "billing"},
                {"kind": "cursor", "session_id": "s-2"},
            ],
            "records": [
                {
                    "kind": "codex",
                    "session_id": "s-1",
                    "record_id": "r-1",
                    "role": "user",
                    "occurred_at": "2026-11-05T08:00:00Z",
                },
                {
                    "kind": "codex",
                    "session_id": "s-1",
                    "record_id": "r-2",
                    "role": "user",
                    "occurred_at": "2026-11-05T08:00:00",
                },
            ],
            "usage": [
                {
                    "kind": "claude_code",
                    "session_id": "s-3",
                    "invocation_id": "msg_9",
                    "occurred_at": "2026-11-05T08:00:01Z",
                    "provider": "anthropic",
                    "model": "claude-sonnet-4-5",
                    "tokens": {"input_uncached": 5, "output": 9},
                },
                {
                    "kind": "codex",
                    "session_id": "s-1",
                    "invocation_id": "i-1",
                    "occurred_at": "2026-11-05T08:00:01Z",
                    "provider": "openai",
                    "model": "gpt-5.1",
                    "tokens": {"output": -1},
                },
            ],
        }
    )
    items, rejected = batch_items(batch)
    assert rejected == [
        {"section": "sessions", "index": 1, "code": "invalid_item"},
        {"section": "records", "index": 1, "code": "invalid_item"},
        {"section": "usage", "index": 1, "code": "invalid_item"},
    ]
    assert [item.quarantine for item in items] == [
        None,
        "invalid_item",
        None,
        "invalid_item",
        None,
        "invalid_item",
    ]
    usage = items[4].result.usage[0] if items[4].result else None
    assert usage is not None
    assert (usage.identity_scope, usage.identity) == ("", "msg:msg_9")
    assert usage.tokens == TokenCounts(5, None, None, 9, None)
    record = items[2].result.records[0] if items[2].result else None
    assert record is not None and record.record_key == "s-1|batch:r-1"
