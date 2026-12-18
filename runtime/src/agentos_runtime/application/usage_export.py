"""Tenant-scoped, snapshot-bounded, cursor-paginated export of native usage (brief section 5),
in the `UsagePage` shape every usage source exposes (`contracts/http/ingestion/v1`)."""

from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID

from agentos_runtime.adapters import events
from agentos_runtime.adapters.store import RunStore
from agentos_runtime.application.cursors import CursorCodec, InvalidCursor
from agentos_runtime.domain.pricing import CATEGORIES


@dataclass(frozen=True, slots=True)
class ExportPage:
    items: list[dict[str, Any]]
    next_cursor: str | None
    boundary: int
    as_of: str


def export_record(row: Any) -> dict[str, Any]:
    data = events.usage_data(row)
    return {
        "usage_id": row.usage_id,
        "sequence": row.sequence,
        "source": data["source"],
        "occurred_at": data["occurred_at"],
        "recorded_at": events.iso(row.recorded_at),
        "provider": row.provider,
        "model": row.model,
        "invocation_id": None,
        "tokens": {name: getattr(row, name) for name in (*CATEGORIES, "reasoning")},
        "missing_categories": data["missing_categories"],
        "confirmed": not data["missing_categories"],
        "pricing": data["pricing"],
    }


class UsageExporter:
    def __init__(self, store: RunStore, codec: CursorCodec) -> None:
        self._store = store
        self._codec = codec

    async def page(
        self,
        tenant_id: UUID,
        *,
        occurred_from: datetime | None,
        occurred_to: datetime | None,
        since_boundary: int | None,
        cursor: str | None,
        limit: int,
    ) -> ExportPage:
        if occurred_from and occurred_to and occurred_from >= occurred_to:
            raise InvalidCursor()
        binding = {
            "t": str(tenant_id),
            "f": events.iso(occurred_from) if occurred_from else None,
            "u": events.iso(occurred_to) if occurred_to else None,
            "sb": since_boundary,
        }
        if cursor:
            payload = self._codec.decode(cursor, kind="usage", binding=binding)
            boundary, as_of, after = int(payload["b"]), str(payload["a"]), int(payload["s"])
        else:
            boundary, snapshot = await self._store.usage_boundary(tenant_id)
            as_of, after = events.iso(snapshot), since_boundary or 0
        rows = await self._store.usage_page(
            tenant_id,
            after=after,
            boundary=boundary,
            occurred_from=occurred_from,
            occurred_to=occurred_to,
            limit=limit + 1,
        )
        next_cursor = None
        if len(rows) > limit:
            rows = rows[:limit]
            next_cursor = self._codec.encode(
                binding | {"k": "usage", "b": boundary, "a": as_of, "s": rows[-1].sequence}
            )
        return ExportPage([export_record(row) for row in rows], next_cursor, boundary, as_of)
