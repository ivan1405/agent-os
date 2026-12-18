import logging
import re
import time
import uuid
from contextvars import ContextVar

from starlette.types import ASGIApp, Message, Receive, Scope, Send

HEADER = b"x-correlation-id"
_VALID = re.compile(r"^[A-Za-z0-9._:-]{1,64}$")
_correlation_id: ContextVar[str | None] = ContextVar("correlation_id", default=None)
_access_log = logging.getLogger("agentos.access")


def current_correlation_id() -> str | None:
    return _correlation_id.get()


def _incoming_id(scope: Scope) -> str | None:
    for name, value in scope.get("headers", []):
        if name != HEADER:
            continue
        candidate = value.decode("latin-1")
        return candidate if _VALID.match(candidate) else None
    return None


class CorrelationIdMiddleware:
    """Accepts a well-formed X-Correlation-Id or generates one, echoes it and logs the request.

    Access logs record method, path, status and duration only: never query strings or bodies.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        correlation_id = _incoming_id(scope) or uuid.uuid4().hex
        token = _correlation_id.set(correlation_id)
        status = 500
        started = time.perf_counter()

        async def send_with_header(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = [(k, v) for k, v in message.get("headers", []) if k != HEADER]
                headers.append((HEADER, correlation_id.encode("latin-1")))
                message = {**message, "headers": headers}
            await send(message)

        try:
            await self.app(scope, receive, send_with_header)
        finally:
            path = scope.get("path", "")
            if not path.startswith("/health/"):
                _access_log.info(
                    "request",
                    extra={
                        "fields": {
                            "method": scope.get("method"),
                            "path": path,
                            "status": status,
                            "duration_ms": round((time.perf_counter() - started) * 1000, 1),
                        }
                    },
                )
            _correlation_id.reset(token)
