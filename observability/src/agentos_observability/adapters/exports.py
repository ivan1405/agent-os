"""Client for the source services' usage export, used by explicit backfills.

Contract: `contracts/http/ingestion/v1/openapi.yaml`, operationId `exportUsageForService`
(runtime exposes the same path and shape):

    GET {source}/internal/v1/tenants/{tenant_id}/usage
        ?occurred_from=&occurred_to=&limit=&cursor=&since_boundary=
    Authorization: Bearer <observability service token>
    200 UsagePage {items: [UsageRecord], next_cursor: str | null,
                   snapshot: {boundary, as_of}, coverage: {complete, sources: [{reason, ...}]}}

The first page fixes `snapshot.boundary` (the highest per-tenant sequence included). Later pages
follow the opaque cursor, which is bound to the tenant and filters, so every request repeats
them. `since_boundary` returns only usage recorded after an earlier export's boundary. A
UsageRecord carries the usage.recorded.v1 fields Observability reads under the same `usage_id`.
"""

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Protocol
from uuid import UUID

import httpx
from agentos_auth import ServiceTokenProvider

MAX_PAGE_SIZE = 1000
_BOUNDARY = re.compile(r"^[0-9]{1,19}$")


@dataclass(frozen=True, slots=True)
class ExportPage:
    items: list[dict[str, Any]]
    next_cursor: str | None
    boundary: str
    as_of: datetime
    coverage_complete: bool
    coverage_reasons: tuple[str, ...]


class SourceUnavailableError(Exception):
    """The source could not be read; the message is a safe reason code."""


class SourceNotLicensedError(Exception):
    """The source answered `403 module_not_licensed`: the tenant is not licensed for it."""


class UsageExportSource(Protocol):
    name: str

    def pages(
        self,
        tenant_id: UUID,
        from_at: datetime,
        until_at: datetime,
        since_boundary: str | None = None,
    ) -> AsyncIterator[ExportPage]: ...


def parse_page(body: Any) -> ExportPage:
    """One UsagePage. Raises KeyError, TypeError or ValueError when the body does not match."""
    items = body["items"]
    next_cursor = body["next_cursor"]
    boundary = body["snapshot"]["boundary"]
    as_of = datetime.fromisoformat(body["snapshot"]["as_of"])
    complete = body["coverage"]["complete"]
    sources = body["coverage"]["sources"]
    if not isinstance(items, list) or not isinstance(sources, list):
        raise TypeError("items and coverage.sources must be lists")
    if next_cursor is not None and not isinstance(next_cursor, str):
        raise TypeError("next_cursor must be a string or null")
    if not isinstance(boundary, str) or not _BOUNDARY.match(boundary):
        raise ValueError("snapshot.boundary must be a decimal sequence")
    if as_of.tzinfo is None:
        raise ValueError("snapshot.as_of must carry a time zone")
    if not isinstance(complete, bool):
        raise TypeError("coverage.complete must be a boolean")
    reasons = {
        source["reason"]
        for source in sources
        if isinstance(source, dict) and isinstance(source.get("reason"), str)
    }
    return ExportPage(
        items=[item for item in items if isinstance(item, dict)],
        next_cursor=next_cursor or None,
        boundary=boundary,
        as_of=as_of,
        coverage_complete=complete,
        coverage_reasons=tuple(sorted(reasons)),
    )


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
        self._base = f"{base_url.rstrip('/')}/internal/v1/tenants"
        self._tokens = tokens
        self._http = http
        self._page_size = max(1, min(page_size, MAX_PAGE_SIZE))
        self._max_pages = max_pages

    async def pages(
        self,
        tenant_id: UUID,
        from_at: datetime,
        until_at: datetime,
        since_boundary: str | None = None,
    ) -> AsyncIterator[ExportPage]:
        params: dict[str, str | int] = {
            "occurred_from": from_at.isoformat(),
            "occurred_to": until_at.isoformat(),
            "limit": self._page_size,
        }
        if since_boundary is not None:
            params["since_boundary"] = since_boundary
        cursor: str | None = None
        for _ in range(self._max_pages):
            try:
                response = await self._http.get(
                    f"{self._base}/{tenant_id}/usage",
                    params={**params, "cursor": cursor} if cursor else params,
                    headers=await self._tokens.headers(),
                    timeout=10.0,
                )
                response.raise_for_status()
                page = parse_page(response.json())
            except httpx.HTTPStatusError as exc:
                if _not_licensed(exc.response):
                    raise SourceNotLicensedError("module_not_licensed") from exc
                raise SourceUnavailableError(f"http_{exc.response.status_code}") from exc
            except httpx.HTTPError as exc:
                raise SourceUnavailableError("unreachable") from exc
            except (ValueError, KeyError, TypeError) as exc:
                raise SourceUnavailableError("invalid_response") from exc
            yield page
            cursor = page.next_cursor
            if not cursor:
                return
        raise SourceUnavailableError("too_many_pages")


def _not_licensed(response: httpx.Response) -> bool:
    """Only the error envelope's `module_not_licensed` code; any other 403 is an outage."""
    if response.status_code != 403:
        return False
    try:
        return bool(response.json()["error"]["code"] == "module_not_licensed")
    except (ValueError, KeyError, TypeError):
        return False
