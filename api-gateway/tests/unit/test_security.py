import pytest
from agentos_service_kit import ApiError
from starlette.requests import Request

from agentos_api_gateway.security import check_csrf, check_path

GATEWAY = "localhost:8080"


def request(method: str, headers: dict[str, str]) -> Request:
    raw = [(b"host", GATEWAY.encode())] + [
        (name.lower().encode(), value.encode()) for name, value in headers.items()
    ]
    scope = {
        "type": "http",
        "method": method,
        "path": "/api/v1/registry/agents",
        "raw_path": b"/api/v1/registry/agents",
        "query_string": b"",
        "headers": raw,
        "scheme": "http",
        "server": ("localhost", 8080),
    }
    return Request(scope)


def verdict(method: str, headers: dict[str, str], allowed: frozenset[str] = frozenset()) -> str:
    try:
        check_csrf(request(method, headers), allowed)
    except ApiError as exc:
        assert (exc.status, exc.code) == (403, "forbidden")
        return "blocked"
    return "allowed"


COOKIE = {"Cookie": "agentos_at=token"}


def test_csrf_decisions() -> None:
    cases = [
        ("GET", {**COOKIE, "Origin": "https://evil.example"}),
        ("POST", {**COOKIE, "Origin": "http://localhost:8080"}),
        ("POST", {**COOKIE, "Origin": "https://evil.example"}),
        ("POST", {"Origin": "https://evil.example"}),
        ("POST", {**COOKIE, "Origin": "null"}),
        ("POST", COOKIE),
        ("POST", {**COOKIE, "Referer": "http://localhost:8080/registry"}),
        ("POST", {**COOKIE, "Referer": "https://evil.example/page"}),
        ("POST", {**COOKIE, "Sec-Fetch-Site": "same-origin"}),
        ("POST", {**COOKIE, "Sec-Fetch-Site": "cross-site"}),
        ("POST", {**COOKIE, "Authorization": "Bearer token"}),
        ("POST", {}),
        ("DELETE", {"Authorization": "Bearer token", "Origin": "https://evil.example"}),
        ("PATCH", {"Cookie": "agentos_rt=refresh"}),
    ]
    assert [verdict(method, headers) for method, headers in cases] == [
        "allowed",
        "allowed",
        "blocked",
        "blocked",
        "blocked",
        "blocked",
        "allowed",
        "blocked",
        "allowed",
        "blocked",
        "allowed",
        "allowed",
        "blocked",
        "blocked",
    ]


def test_configured_origins_are_trusted() -> None:
    allowed = frozenset({"https://agentos.example"})
    headers = {**COOKIE, "Origin": "https://agentos.example"}
    assert verdict("PUT", headers, allowed) == "allowed"
    assert verdict("PUT", headers) == "blocked"


@pytest.mark.parametrize(
    ("path", "raw", "accepted"),
    [
        ("/api/v1/registry/agents/abc", b"/api/v1/registry/agents/abc", True),
        (
            "/api/v1/registry/../../internal/v1/jwks",
            b"/api/v1/registry/../../internal/v1/jwks",
            False,
        ),
        ("/api/v1/registry/../x", b"/api/v1/registry/%2e%2e/x", False),
        ("/api/v1/registry/a/b", b"/api/v1/registry/a%2Fb", False),
        ("/api/v1/registry/./agents", b"/api/v1/registry/./agents", False),
        ("/api/v1/registry/a\\b", b"/api/v1/registry/a%5cb", False),
    ],
)
def test_paths_that_could_re_route_upstream_are_rejected(
    path: str, raw: bytes, accepted: bool
) -> None:
    try:
        check_path({"path": path, "raw_path": raw})
    except ApiError as exc:
        assert (exc.status, exc.code) == (400, "bad_request")
        assert not accepted
    else:
        assert accepted
