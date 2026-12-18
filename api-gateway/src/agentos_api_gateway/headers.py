from collections.abc import Iterable

HOP_BY_HOP = frozenset(
    {
        "connection",
        "keep-alive",
        "proxy-authenticate",
        "proxy-authorization",
        "proxy-connection",
        "te",
        "trailer",
        "trailers",
        "transfer-encoding",
        "upgrade",
    }
)
_SPOOFABLE_EXACT = frozenset({"forwarded", "x-real-ip", "x-user", "x-correlation-id"})
_SPOOFABLE_PREFIXES = (
    "x-tenant",
    "x-user-",
    "x-role",
    "x-entitlement",
    "x-principal",
    "x-forwarded-",
)
RawHeaders = Iterable[tuple[bytes, bytes]]


def _connection_tokens(headers: list[tuple[str, bytes]]) -> set[str]:
    tokens: set[str] = set()
    for name, value in headers:
        if name == "connection":
            tokens.update(
                t.strip().lower() for t in value.decode("latin-1").split(",") if t.strip()
            )
    return tokens


def is_spoofable(name: str) -> bool:
    return name in _SPOOFABLE_EXACT or name.startswith(_SPOOFABLE_PREFIXES)


def upstream_request_headers(
    raw: RawHeaders, correlation_id: str | None
) -> list[tuple[bytes, bytes]]:
    """Inbound headers minus hop-by-hop, Host, Content-Length and every spoofable identity header."""
    decoded = [(name.decode("latin-1").lower(), value) for name, value in raw]
    dropped = HOP_BY_HOP | _connection_tokens(decoded) | {"host", "content-length"}
    kept = [
        (name.encode("latin-1"), value)
        for name, value in decoded
        if name not in dropped and not is_spoofable(name)
    ]
    if correlation_id:
        kept.append((b"x-correlation-id", correlation_id.encode("latin-1")))
    return kept


def downstream_response_headers(raw: RawHeaders) -> list[tuple[bytes, bytes]]:
    decoded = [(name.decode("latin-1").lower(), value) for name, value in raw]
    dropped = HOP_BY_HOP | _connection_tokens(decoded)
    return [(name.encode("latin-1"), value) for name, value in decoded if name not in dropped]
