"""Usage export with a snapshot boundary fixed by the first page and carried in the cursor."""

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncConnection

from agentos_ingestion.adapters import queries
from agentos_ingestion.adapters.store import iso
from agentos_ingestion.domain.cursor import CursorCodec, InvalidCursorError

LISTING = "usage"


def _text(value: datetime | None) -> str | None:
    return iso(value) if value is not None else None


async def export_usage(
    conn: AsyncConnection,
    codec: CursorCodec,
    tenant_id: UUID,
    *,
    cursor: str | None,
    limit: int,
    occurred_from: datetime | None,
    occurred_to: datetime | None,
    since_boundary: int | None,
) -> dict[str, Any]:
    window = {"f": _text(occurred_from), "t": _text(occurred_to), "s": since_boundary}
    if cursor:
        position = codec.decode(cursor, LISTING, tenant_id)
        for key, value in window.items():
            if value is not None and position.get(key) != value:
                raise InvalidCursorError("cursor filters differ from the request")
        try:
            after, boundary, as_of = int(position["a"]), int(position["b"]), str(position["o"])
            window = {"f": position.get("f"), "t": position.get("t"), "s": position.get("s")}
        except (KeyError, TypeError, ValueError) as exc:
            raise InvalidCursorError("malformed cursor") from exc
    else:
        boundary = await queries.export_boundary(conn, tenant_id)
        after = since_boundary or 0
        as_of = iso(datetime.now(UTC))
    start = datetime.fromisoformat(window["f"]) if isinstance(window["f"], str) else None
    end = datetime.fromisoformat(window["t"]) if isinstance(window["t"], str) else None
    items, last = await queries.usage_page(
        conn,
        tenant_id,
        after=after,
        boundary=boundary,
        occurred_from=start,
        occurred_to=end,
        limit=limit,
    )
    next_cursor = None
    if last is not None:
        next_cursor = codec.encode(
            LISTING, tenant_id, {"a": last, "b": boundary, "o": as_of, **window}
        )
    return {
        "items": items,
        "next_cursor": next_cursor,
        "snapshot": {"boundary": str(boundary), "as_of": as_of},
        "coverage": await queries.coverage(conn, tenant_id),
    }
