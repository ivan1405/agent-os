# Identity

Core module. Users, tenants and memberships (one role per tenant: `viewer`,
`builder`, `admin`) plus a separate platform-operator flag; sign-in sessions,
service tokens and the Ed25519 keys every service verifies tokens against.
Implements [`contracts/auth/README.md`](../contracts/auth/README.md) and
[`claims.schema.json`](../contracts/auth/claims.schema.json). HTTP contract:
[`contracts/http/identity/v1/openapi.yaml`](../contracts/http/identity/v1/openapi.yaml).

## Behaviour

- `POST /api/v1/auth/login` verifies an Argon2id hash, rate-limits repeated
  failures per email and sets `agentos_at` (15 min) and `agentos_rt` (8 h,
  path `/api/v1/auth`) HttpOnly cookies. The JSON body carries the access token
  for API clients, never the refresh token.
- `POST /api/v1/auth/refresh` rotates the refresh token. Presenting a used
  refresh token revokes the whole session family; every token of that session
  stops working.
- `POST /api/v1/auth/logout` revokes the session. `POST /api/v1/auth/switch-tenant`
  re-issues tokens for another membership. `GET /api/v1/me` returns the user,
  active tenant and memberships.
- Tenant admins list members and change roles (`/api/v1/identity/members`; the
  last admin cannot be demoted) and choose which actions need a governance
  approval (`/api/v1/tenants/current/approval-requirements`, default none).
  Operators list tenants (`/api/v1/identity/tenants`) and hold no tenant data
  rights. Another tenant's ids answer 404; cursors are signed and bound to the
  tenant.
- Internal: `GET /internal/v1/jwks` (current key and optional previous key),
  `POST /internal/v1/service-tokens` (5 min tokens for modules whose
  `service_secret` SHA-256 matches `service_clients.json`; the file is re-read
  when it changes) and `GET /internal/v1/tenants/{id}/approval-requirements`
  for governance, runtime, distribution, marketplace and registry.
- `AGENTOS_ENV=development` seeds your own sign-in after migrations
  (`AGENTOS_DEV_USER_EMAIL`, an admin of `AGENTOS_DEV_USER_TENANTS`, by default the Local
  `workspace` tenant of [`dev-accounts.json`](../contracts/auth/dev-accounts.json)). The
  synthetic tenants and users in that file are seeded only with `AGENTOS_SAMPLE_DATA=on`.
  Any other environment refuses to seed.

## Configuration

| Variable | Default |
| --- | --- |
| `AGENTOS_ENV` | `production` |
| `AGENTOS_SAMPLE_DATA` | `off`; `on` also seeds the synthetic accounts (development only) |
| `AGENTOS_SECRETS_DIR` | `/run/agentos` (`db_password`, `signing_key.pem`, optional `signing_key.previous.pem`, `service_clients.json`) |
| `AGENTOS_DATABASE_HOST` / `_PORT` / `_NAME` / `_USER` | `postgres` / `5432` / `identity` / `identity` |
| `AGENTOS_DATABASE_URL` | unset; overrides the above (tests) |

Cookies carry the `Secure` flag except when `AGENTOS_ENV=development` (plain-HTTP localhost).

## Commands

```bash
uv run agentos-identity migrate        # alembic upgrade head (+ dev seed in development)
uv run agentos-identity api            # serve on 0.0.0.0:8000
uv run agentos-identity openapi > ../contracts/http/identity/v1/openapi.yaml
uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest
```

Integration tests use `AGENTOS_TEST_DATABASE_URL` (a PostgreSQL 17 superuser
URL) or start `postgres:17-alpine` in Docker on a random host port.
