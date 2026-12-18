# API gateway

Core module and the only backend published to the host
(`127.0.0.1:${AGENTOS_HTTP_PORT:-8080}`). Stateless. HTTP contract:
[`contracts/http/api-gateway/v1/openapi.yaml`](../contracts/http/api-gateway/v1/openapi.yaml).

## Routing

- The route table comes from `contracts/modules/catalog.json`, copied into the
  image at build time (`AGENTOS_CATALOG`). Every manifest route prefix is
  forwarded unchanged to `http://<service.host>:<service.port>`; the longest
  whole-segment prefix wins (`/api/v1/me/capabilities` before `/api/v1/me`,
  never `/api/v1/meta`). Only catalog hosts are ever contacted.
- `/mcp` goes to distribution (its catalog entry, else
  `AGENTOS_DISTRIBUTION_URL`). Any other non-API path goes to the frontend
  (`AGENTOS_FRONTEND_URL`, set it empty to disable). Unknown `/api/...` paths answer
  `404 not_found`.
- `/internal/...` is never forwarded (404). Paths with dot segments or encoded
  `/`, `\` or `.` are rejected (400) so they cannot be re-routed upstream.
- A module that is in the catalog but not deployed, or not listening yet,
  answers `503 module_unavailable`; the next request after it starts succeeds.
  Upstream timeouts answer `504 dependency_unavailable`.
- Responses are streamed chunk by chunk (SSE included; requests that accept
  `text/event-stream` have no read timeout). Repeated `Set-Cookie` headers are
  preserved.

## Request hygiene

- Stripped before forwarding: `X-Tenant*`, `X-User`, `X-User-*`, `X-Role*`,
  `X-Entitlement*`, `X-Principal*`, `X-Forwarded-*`, `Forwarded`,
  `X-Real-IP`, hop-by-hop headers and the client's `X-Correlation-Id`, which is
  replaced by the validated or generated correlation ID (echoed on the
  response).
- CSRF: an unsafe request (`POST`, `PUT`, `PATCH`, `DELETE`) with an `Origin`
  must come from the gateway's own host or `AGENTOS_ALLOWED_ORIGINS`. Without
  `Origin`, a request carrying a session cookie and no bearer token needs a
  same-origin `Referer` or `Sec-Fetch-Site: same-origin`.
- Bodies over `AGENTOS_GATEWAY_MAX_BODY_BYTES` (10 MiB) answer `413`.
- Every response gets `nosniff`, `X-Frame-Options: DENY`, a referrer,
  opener, resource and permissions policy; API responses get
  `Content-Security-Policy: default-src 'none'` and `Cache-Control: no-store`
  unless the module set one; frontend responses keep their own CSP or get a
  `'self'`-only default.
- Non-public routes need a valid identity token (cookie or bearer, verified
  against the identity JWKS). For a module whose actions all need its
  entitlement, the gateway also asks licensing for the user's active tenant
  and denies with `403 module_not_licensed`, or `503 dependency_unavailable`
  when licensing does not answer (fail closed, no cache). Modules enforce
  roles and licences again themselves.

## Capabilities

`GET /api/v1/me/capabilities` follows
[`capabilities.example.json`](../contracts/auth/capabilities.example.json) and
adds `reason` per module and `partial`:

- `available`: the module's readiness endpoint answered 200 (cached
  `AGENTOS_GATEWAY_READINESS_TTL` = 5 s).
- `licensed`: core modules always; otherwise the tenant's grant is `active`
  (one internal call to licensing per request; `partial: true` and
  `licensed: false` when licensing is down).
- `actions`: manifest actions whose `min_role` the caller satisfies; licensed
  actions only with an active grant; none when unavailable.
- `reason`: `unavailable`, else `unlicensed`, else `forbidden` (no permitted
  action), else `available`.

## Configuration

| Variable | Default |
| --- | --- |
| `AGENTOS_SECRETS_DIR` | `/run/agentos` (`service_secret`) |
| `AGENTOS_IDENTITY_URL` / `AGENTOS_LICENSING_URL` | `http://identity:8000` / `http://licensing:8000` |
| `AGENTOS_FRONTEND_URL` | `http://frontend:8000` |
| `AGENTOS_DISTRIBUTION_URL` | `http://distribution:8000` (when distribution is not in the catalog) |
| `AGENTOS_ALLOWED_ORIGINS` | empty (same host only) |
| `AGENTOS_GATEWAY_MAX_BODY_BYTES` | `10485760` |
| `AGENTOS_GATEWAY_READ_TIMEOUT` | `60` seconds |
| `AGENTOS_GATEWAY_READINESS_TTL` | `5` seconds |

`GET /health/ready` checks that identity and licensing are live.

## Commands

```bash
uv run agentos-api-gateway api
uv run agentos-api-gateway openapi > ../contracts/http/api-gateway/v1/openapi.yaml
uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest
```

Integration tests start the gateway and stand-in modules with uvicorn on free
loopback ports; they need no database or broker.
