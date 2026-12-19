# Licensing

Core module. Plans, per-tenant module grants with validity windows, limits and
status, an append-only audit trail, and the entitlement decision every service
asks before a licensed action. HTTP contract:
[`contracts/http/licensing/v1/openapi.yaml`](../contracts/http/licensing/v1/openapi.yaml).

## Behaviour

- Licensable modules are the modules in `contracts/modules/catalog.json` that
  declare an `entitlement`. The catalog is copied into the image at build time
  (`AGENTOS_CATALOG`), so rebuild after `make catalog`.
- One grant per tenant and entitlement. Stored status is `active`, `suspended`,
  `revoked` or `expired`; the effective status is computed at request time, so a
  grant past `valid_until` answers `expired` immediately and one before
  `valid_from` answers `none`. A sweep persists time-based expiry every
  `AGENTOS_LICENSE_EXPIRY_INTERVAL` seconds.
- Transitions: suspend (active), revoke (active, suspended, expired),
  reactivate (suspended, revoked, expired; an expired grant needs a new
  `valid_until`). `PATCH` changes validity, limits or plan of an active or
  pending grant. Invalid transitions answer `409 conflict`.
- Limits are non-negative decimals keyed by snake_case names and rendered as
  decimal strings (money in USD). Grant limits override the plan's defaults.
- Every change writes an audit row (`license_audit`, protected against
  `UPDATE`, `DELETE` and `TRUNCATE` by a trigger) and a `license.changed.v1`
  event to the transactional outbox in the same transaction; the relay in the
  API process publishes it to JetStream.
- Development default: when `AGENTOS_ENV=development` and `AGENTOS_DEV_LICENSES=all`,
  `agentos-licensing migrate` grants every licensable module to the Local `workspace`
  tenant in `contracts/auth/dev-accounts.json`, plus its synthetic tenants when
  `AGENTOS_SAMPLE_DATA=on` (actor `system:dev-licenses`). It only creates
  missing grants, so a grant an operator suspended or revoked stays that way on the
  next start. Outside development it never runs.
- Operators (`op: true`) manage plans and grants and read the audit. Tenant
  admins read their own tenant's licenses at `GET /api/v1/licensing/tenant`;
  the tenant always comes from the verified token.
- Internal, for service tokens of catalog modules:
  `GET /internal/v1/entitlements/{tenant_id}/{entitlement}` answers exactly
  `{"status", "valid_until", "limits"}` as `agentos_auth.EntitlementClient`
  expects, and `GET /internal/v1/entitlements/{tenant_id}` answers every
  licensable module at once (used by the gateway's capabilities).

## Configuration

| Variable | Default |
| --- | --- |
| `AGENTOS_SECRETS_DIR` | `/run/agentos` (`db_password`, `service_secret`, `broker_password`) |
| `AGENTOS_DATABASE_HOST` / `_PORT` / `_NAME` / `_USER` | `postgres` / `5432` / `licensing` / `licensing` |
| `AGENTOS_DATABASE_URL` | unset; overrides the above (tests) |
| `AGENTOS_IDENTITY_URL` | `http://identity:8000` |
| `AGENTOS_NATS_URL` | `nats://nats:4222` |
| `AGENTOS_CATALOG` | `/app/catalog.json` |
| `AGENTOS_LICENSE_EXPIRY_INTERVAL` | `30` |
| `AGENTOS_DEV_LICENSES` | `none` (`all` in Compose; only used when `AGENTOS_ENV=development`) |
| `AGENTOS_DEV_ACCOUNTS` | `/app/dev-accounts.json` |
| `AGENTOS_SAMPLE_DATA` | `off`; `on` also licenses the synthetic tenants |

## Commands

```bash
uv run agentos-licensing migrate
uv run agentos-licensing api
uv run agentos-licensing openapi > ../contracts/http/licensing/v1/openapi.yaml
uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest
```

Integration tests use `AGENTOS_TEST_DATABASE_URL` or a Docker
`postgres:17-alpine`, and start `nats:2.11-alpine` in Docker with the module's
broker ACL.
