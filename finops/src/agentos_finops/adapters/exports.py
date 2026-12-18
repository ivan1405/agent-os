"""Client for the source services' paginated usage exports (used by explicit backfills).

Assumed contract until ingestion and runtime publish theirs (listed as a contract request):

    GET {source}/internal/v1/usage-exports/{tenant_id}?from=&until=&limit=&cursor=
    Authorization: Bearer <service token of the caller>
    200 {"items": [<usage.recorded.v1 data>], "next_cursor": str | null,
         "snapshot_at": date-time, "available_from": date-time | null}

The first page fixes the snapshot boundary; later pages (via the opaque cursor) only return
records recorded at or before it. `available_from` is the oldest retained record time.
"""

from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

import httpx
from agentos_auth import ServiceTokenProvider


@dataclass(frozen=True, slots=True)
class ExportPage:
    items: list[dict[str, Any]]
    snapshot_at: datetime | None
    available_from: datetime | None


class SourceUnavailableError(Exception):
    """The source could not be read; the message is a safe reason code."""


class UsageExportSource(Protocol):
    name: str

    def pages(
        self, tenant_id: UUID, from_at: datetime, until_at: datetime
    ) -> AsyncIterator[ExportPage]: ...


def _parse_time(value: object) -> datetime | None:
    if not isinstance(value, str):
        return None
    return datetime.fromisoformat(value)


class HttpUsageExport:
    def __init__(
        self,
        name: str,
        base_url: str,
        tokens: ServiceTokenProvider,
        http: httpx.AsyncClient,
        *,
        page_size: int = 500,
        max_pages: int = 10_000,
    ) -> None:
        self.name = name
        self._base = f"{base_url.rstrip('/')}/internal/v1/usage-exports"
        self._tokens = tokens
        self._http = http
        self._page_size = page_size
        self._max_pages = max_pages

    async def pages(
        self, tenant_id: UUID, from_at: datetime, until_at: datetime
    ) -> AsyncIterator[ExportPage]:
        cursor: str | None = None
        for _ in range(self._max_pages):
            params: dict[str, str | int] = {
                "from": from_at.isoformat(),
                "until": until_at.isoformat(),
                "limit": self._page_size,
            }
            if cursor:
                params["cursor"] = cursor
            try:
                response = await self._http.get(
                    f"{self._base}/{tenant_id}",
                    params=params,
                    headers=await self._tokens.headers(),
                    timeout=10.0,
                )
                response.raise_for_status()
                body = response.json()
                items = body["items"]
                if not isinstance(items, list):
                    raise TypeError("items is not a list")
            except httpx.HTTPStatusError as exc:
                raise SourceUnavailableError(f"http_{exc.response.status_code}") from exc
            except httpx.HTTPError as exc:
                raise SourceUnavailableError("unreachable") from exc
            except (ValueError, KeyError, TypeError) as exc:
                raise SourceUnavailableError("invalid_response") from exc
            yield ExportPage(
                items=[item for item in items if isinstance(item, dict)],
                snapshot_at=_parse_time(body.get("snapshot_at")),
                available_from=_parse_time(body.get("available_from")),
            )
            cursor = body.get("next_cursor")
            if not cursor:
                return
        raise SourceUnavailableError("too_many_pages")
