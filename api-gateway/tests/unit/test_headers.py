from agentos_api_gateway.headers import downstream_response_headers, upstream_request_headers
from agentos_api_gateway.proxy import public_location


def test_spoofable_and_hop_by_hop_headers_never_reach_a_module() -> None:
    inbound = [
        (b"Host", b"localhost:8080"),
        (b"Content-Length", b"12"),
        (b"Connection", b"keep-alive, X-Debug-Token"),
        (b"X-Debug-Token", b"abc"),
        (b"Transfer-Encoding", b"chunked"),
        (b"X-Tenant-Id", b"6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02"),
        (b"X-Tenant", b"contoso"),
        (b"X-User-Id", b"someone"),
        (b"X-User", b"someone"),
        (b"X-Role", b"admin"),
        (b"X-Roles", b"admin,operator"),
        (b"X-Entitlements", b"finops"),
        (b"X-Principal-Id", b"service:registry"),
        (b"X-Forwarded-For", b"10.0.0.1"),
        (b"X-Forwarded-Host", b"evil.example"),
        (b"Forwarded", b"for=10.0.0.1"),
        (b"X-Real-IP", b"10.0.0.1"),
        (b"X-Correlation-Id", b"client-chosen"),
        (b"Authorization", b"Bearer token"),
        (b"Cookie", b"agentos_at=token"),
        (b"Content-Type", b"application/json"),
        (b"Accept", b"text/event-stream"),
        (b"Idempotency-Key", b"k-1"),
    ]
    assert upstream_request_headers(inbound, "corr-1") == [
        (b"authorization", b"Bearer token"),
        (b"cookie", b"agentos_at=token"),
        (b"content-type", b"application/json"),
        (b"accept", b"text/event-stream"),
        (b"idempotency-key", b"k-1"),
        (b"x-correlation-id", b"corr-1"),
    ]


def test_response_headers_keep_repeated_cookies_and_drop_hop_by_hop() -> None:
    upstream = [
        (b"content-type", b"application/json"),
        (b"content-length", b"2"),
        (b"set-cookie", b"agentos_at=a; HttpOnly"),
        (b"set-cookie", b"agentos_rt=r; HttpOnly; Path=/api/v1/auth"),
        (b"connection", b"keep-alive"),
        (b"keep-alive", b"timeout=5"),
        (b"transfer-encoding", b"chunked"),
    ]
    assert downstream_response_headers(upstream) == [
        (b"content-type", b"application/json"),
        (b"content-length", b"2"),
        (b"set-cookie", b"agentos_at=a; HttpOnly"),
        (b"set-cookie", b"agentos_rt=r; HttpOnly; Path=/api/v1/auth"),
    ]


def test_only_redirects_to_the_upstream_itself_are_rewritten() -> None:
    headers = [
        (b"location", b"http://identity:8000?next=1"),
        (b"x-other", b"http://identity:8000/"),
    ]
    assert public_location(headers, "http://identity:8000") == [
        (b"location", b"/?next=1"),
        (b"x-other", b"http://identity:8000/"),
    ]
    assert public_location([(b"location", b"http://identity:80001/x")], "http://identity:8000") == [
        (b"location", b"http://identity:80001/x")
    ]
    unicode_host = [(b"location", b"https://login.example/"), (b"content-type", b"text/html")]
    assert public_location(unicode_host, "http://\u4f8b\u3048.jp") == unicode_host
