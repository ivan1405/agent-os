from urllib.parse import urlsplit

from agentos_service_kit import ApiError
from starlette.requests import Request
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from agentos_api_gateway.catalog import matches

UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
SESSION_COOKIES = ("agentos_at", "agentos_rt")
API_CSP = b"default-src 'none'; frame-ancestors 'none'; base-uri 'none'"
FRONTEND_CSP = (
    b"default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    b"img-src 'self' data:; font-src 'self' data:; connect-src 'self'; "
    b"frame-ancestors 'none'; base-uri 'self'; form-action 'self'; object-src 'none'"
)
COMMON_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"x-frame-options", b"DENY"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"cross-origin-opener-policy", b"same-origin"),
    (b"cross-origin-resource-policy", b"same-origin"),
    (b"permissions-policy", b"camera=(), microphone=(), geolocation=(), payment=()"),
)
_REPLACED = frozenset(name for name, _ in COMMON_HEADERS) | {b"server", b"x-powered-by"}
_FORBIDDEN_RAW = (b"%2f", b"%5c", b"%2e", b"%00", b"\\")


def is_api_path(path: str) -> bool:
    return any(matches(path, prefix) for prefix in ("/api", "/mcp", "/health", "/internal"))


def is_internal(path: str) -> bool:
    return matches(path.lower(), "/internal")


def check_path(scope: Scope) -> None:
    """Rejects dot segments and encoded separators that could re-route a request upstream."""
    raw = bytes(scope.get("raw_path") or scope["path"].encode("utf-8")).lower()
    segments = str(scope["path"]).split("/")
    if any(token in raw for token in _FORBIDDEN_RAW) or any(s in (".", "..") for s in segments):
        raise ApiError(400, "bad_request", "The request path is not allowed.")


def _origin(value: str) -> str | None:
    parts = urlsplit(value)
    if not parts.scheme or not parts.netloc:
        return None
    return f"{parts.scheme}://{parts.netloc}".lower()


def check_csrf(request: Request, allowed_origins: frozenset[str]) -> None:
    """Unsafe browser requests must come from this origin or a configured one.

    A present Origin is always checked (this also blocks cross-site sign-in). Without Origin,
    cookie-authenticated requests need a same-origin Referer or Sec-Fetch-Site; API clients that
    send a bearer token and no session cookie are not subject to CSRF.
    """
    if request.method not in UNSAFE_METHODS:
        return
    host = request.headers.get("host", "").lower()

    def trusted(value: str | None) -> bool:
        origin = _origin(value) if value else None
        if origin is None:
            return False
        return origin in allowed_origins or urlsplit(origin).netloc == host

    origin = request.headers.get("origin")
    if origin is not None:
        if not trusted(origin):
            raise ApiError(403, "forbidden", "Cross-site request blocked.")
        return
    has_session_cookie = any(name in request.cookies for name in SESSION_COOKIES)
    has_bearer = request.headers.get("authorization", "").lower().startswith("bearer ")
    if not has_session_cookie or has_bearer:
        return
    if trusted(request.headers.get("referer")):
        return
    if request.headers.get("sec-fetch-site") == "same-origin":
        return
    raise ApiError(403, "forbidden", "Cross-site request blocked.")


async def read_body(request: Request, limit: int) -> bytes:
    declared = request.headers.get("content-length")
    if declared is not None:
        try:
            size = int(declared)
        except ValueError:
            raise ApiError(400, "bad_request", "The Content-Length header is invalid.") from None
        if size > limit:
            raise _too_large(limit)
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > limit:
            raise _too_large(limit)
        chunks.append(chunk)
    return b"".join(chunks)


def _too_large(limit: int) -> ApiError:
    return ApiError(413, "bad_request", f"The request body exceeds the {limit} byte limit.")


class SecurityHeadersMiddleware:
    """Sets browser security headers on every response without buffering streamed bodies."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        api = is_api_path(scope["path"])

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                replaced = _REPLACED | ({b"content-security-policy"} if api else set())
                headers = [
                    (name, value)
                    for name, value in message.get("headers", [])
                    if name.lower() not in replaced
                ]
                present = {name.lower() for name, _ in headers}
                headers.extend(COMMON_HEADERS)
                if api:
                    headers.append((b"content-security-policy", API_CSP))
                    if b"cache-control" not in present:
                        headers.append((b"cache-control", b"no-store"))
                elif b"content-security-policy" not in present:
                    headers.append((b"content-security-policy", FRONTEND_CSP))
                message = {**message, "headers": headers}
            await send(message)

        await self.app(scope, receive, send_with_headers)
