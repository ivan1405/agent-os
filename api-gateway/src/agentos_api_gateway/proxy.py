import logging
from collections.abc import AsyncIterator
from http.cookiejar import Cookie, CookieJar, DefaultCookiePolicy
from urllib.request import Request as CookieRequest

import httpx
from agentos_service_kit import ApiError, current_correlation_id
from fastapi import Request, Response
from fastapi.responses import StreamingResponse

from agentos_api_gateway.headers import downstream_response_headers, upstream_request_headers

_log = logging.getLogger("agentos.gateway")
_CLIENT_DEFAULTS = ("accept", "accept-encoding", "user-agent")


class _KeepNoCookies(DefaultCookiePolicy):
    def set_ok(self, cookie: Cookie, request: CookieRequest) -> bool:
        return False

    def return_ok(self, cookie: Cookie, request: CookieRequest) -> bool:
        return False


def upstream_client() -> httpx.AsyncClient:
    """Shared by every caller, so it never keeps a cookie an upstream sets."""
    return httpx.AsyncClient(
        trust_env=False,
        follow_redirects=False,
        cookies=CookieJar(policy=_KeepNoCookies()),
        limits=httpx.Limits(max_connections=500, max_keepalive_connections=100),
    )


def internal_client() -> httpx.AsyncClient:
    return httpx.AsyncClient(trust_env=False, cookies=CookieJar(policy=_KeepNoCookies()))


def public_location(headers: list[tuple[bytes, bytes]], base: str) -> list[tuple[bytes, bytes]]:
    """A redirect the upstream built from its own address points back through the gateway."""
    origin = base.lower()
    rewritten = []
    for name, value in headers:
        if name == b"location":
            location = value.decode("latin-1")
            rest = location[len(origin) :]
            if location.lower().startswith(origin) and rest[:1] in ("/", "?", ""):
                value = (rest if rest.startswith("/") else "/" + rest).encode("latin-1")
        rewritten.append((name, value))
    return rewritten


class Proxy:
    """Forwards one request to a trusted upstream from the catalog and streams the answer back."""

    def __init__(
        self, http: httpx.AsyncClient, connect_timeout: float, read_timeout: float
    ) -> None:
        self._http = http
        self._connect = connect_timeout
        self._read = read_timeout

    async def forward(self, request: Request, base: str, name: str, body: bytes) -> Response:
        raw_path = bytes(request.scope.get("raw_path") or request.url.path.encode("utf-8"))
        query = bytes(request.scope.get("query_string", b""))
        url = base + raw_path.decode("latin-1")
        if query:
            url += "?" + query.decode("latin-1")
        streaming = "text/event-stream" in request.headers.get("accept", "").lower()
        timeout = httpx.Timeout(
            connect=self._connect,
            read=None if streaming else self._read,
            write=self._read,
            pool=self._connect,
        )
        outbound = self._http.build_request(
            request.method,
            url,
            headers=upstream_request_headers(request.headers.raw, current_correlation_id()),
            content=body,
            timeout=timeout,
        )
        for header in _CLIENT_DEFAULTS:
            if header not in request.headers:
                outbound.headers.pop(header, None)
        try:
            upstream = await self._http.send(outbound, stream=True)
        except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
            self._warn("module unreachable", name, exc)
            raise ApiError(
                503, "module_unavailable", f"The {name} module is not available right now."
            ) from exc
        except httpx.TimeoutException as exc:
            self._warn("module timed out", name, exc)
            raise ApiError(504, "dependency_unavailable", f"The {name} module timed out.") from exc
        except httpx.HTTPError as exc:
            self._warn("module failed", name, exc)
            raise ApiError(
                502, "dependency_unavailable", f"The {name} module answered unexpectedly."
            ) from exc
        response = StreamingResponse(self._relay(upstream, name), status_code=upstream.status_code)
        response.raw_headers = public_location(
            downstream_response_headers(upstream.headers.raw), base
        )
        return response

    async def _relay(self, upstream: httpx.Response, name: str) -> AsyncIterator[bytes]:
        try:
            async for chunk in upstream.aiter_raw():
                yield chunk
        except httpx.HTTPError as exc:
            self._warn("module stream interrupted", name, exc)
        finally:
            await upstream.aclose()

    @staticmethod
    def _warn(message: str, name: str, exc: Exception) -> None:
        _log.warning(message, extra={"fields": {"module": name, "error_type": type(exc).__name__}})
