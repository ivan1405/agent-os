# Agent OS — instructions for agents and contributors

Agent OS is a governance platform for AI agents: registry, studio, runtime,
ingestion of local agent sessions (Claude Code, Codex, Copilot CLI), usage and cost
(FinOps), evaluations, approvals, licensing and distribution to ChatGPT,
Claude, Microsoft 365 Copilot and MCP clients. The product brief is
[`docs/brief.md`](docs/brief.md). Progress lives in
[`docs/implementation-tracker.md`](docs/implementation-tracker.md).

## Ownership

| Owner | Exclusive paths |
| --- | --- |
| Lead | root files, `infrastructure/`, `packages/`, `contracts/` (except as noted below), `.github/`, `docs/` (shared), final integration |
| A | `identity/`, `licensing/`, `api-gateway/` |
| B | `registry/`, `marketplace/` |
| C | `ingestion/` |
| D | `observability/`, `finops/` |
| E | `studio/`, `runtime/`, `model-gateway/` |
| F | `distribution/` |
| G | `evaluations/`, `governance/` |
| H | `frontend/` |
| I | `tests/` |

- Never edit another owner's paths. Ask the lead for shared changes by
  listing them under **Contract requests** in your PR description.
- You may add or change `contracts/http/<your-module>/v1/openapi.yaml` and the
  event schemas your module owns (`x-owner`), in the same PR as the code.
  Changes to `contracts/events/envelope`, `contracts/auth`,
  `contracts/modules` and `contracts/http/common` are lead-only.
- Branch from `integration`, name branches `devin/<unix-ts>-<module-or-slug>`
  and open PRs into `integration`. Never push to `main`; merging to `main`
  is the repository owner's decision.

## Architecture rules

- One module per top-level directory, independently built, deployed and
  tested. No Python imports across modules. Modules talk over versioned HTTP
  contracts (`contracts/http`) and events (`contracts/events`).
- Each stateful module owns one PostgreSQL database and role named after its
  id with hyphens replaced by underscores (`model-gateway` →
  `model_gateway`). Never read another module's database.
- `packages/` holds technical code only: `agentos-service-kit` (logging,
  correlation ids, error envelope, health), `agentos-auth` (token
  verification, `Auth.require(action)`, licensing client, service tokens),
  `agentos-messaging` (event envelope, JetStream, outbox/inbox). Never put
  domain models, billing, access policy or persistence models there.
- Every module has `module.yaml` validating against
  [`contracts/modules/module.schema.json`](contracts/modules/module.schema.json).
  Validate with `uv run infrastructure/scripts/catalog.py --check`. The
  generated `contracts/modules/catalog.json` drives provisioning, gateway
  routing and licensing; the lead regenerates it (`make catalog`) when
  merging a module. To run your module in the local stack before that, run
  `make catalog` and add your `compose.yaml` to the root `include` locally,
  without committing either.
- Tenant isolation everywhere: every table with tenant data has a
  non-null `tenant_id`, every query filters by the principal's tenant, and
  cursors, cache keys, object keys, events and exports carry the tenant.
  Return `404` (not `403`) for another tenant's resource ids.
- Never log or emit secrets, prompts, model outputs, tool arguments or raw
  file paths. Log identifiers, counts and durations.
- Money is `Decimal` in Python, `NUMERIC` in PostgreSQL, a decimal string in
  JSON. Never floats. Label simulated data as simulated.

## Python module layout

```text
<module>/
  module.yaml            pyproject.toml   uv.lock   .python-version (3.13)
  Dockerfile             compose.yaml     README.md alembic.ini
  migrations/            (Alembic; one linear history)
  src/agentos_<module>/  (package; hyphens become underscores)
    domain/              pure rules, no I/O
    application/         use cases, ports
    adapters/            SQLAlchemy, HTTP clients, broker
    api/                 FastAPI routers and schemas
    main.py              create_app()
    cli.py               `agentos-<module> api|worker|migrate`
  tests/unit/  tests/integration/
```

- `pyproject.toml`: name `agentos-<module>`, Python `>=3.13`, build backend
  `uv_build`, script `agentos-<module> = "agentos_<module>.cli:main"`, shared
  packages as path sources, for example
  `agentos-auth = { path = "../packages/auth" }`. Copy the ruff, mypy
  (`strict = true`) and pytest settings from `packages/auth/pyproject.toml`.
- Stack: FastAPI, Pydantic v2, SQLAlchemy 2 (async, `postgresql+psycopg`),
  Alembic, httpx, uvicorn. Each module keeps its own `uv.lock`.
- Checks, run from the module directory, all must pass:
  `uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest`.
- Integration tests use real PostgreSQL and NATS. Mark them
  `@pytest.mark.integration` and read `AGENTOS_TEST_DATABASE_URL`; start NATS
  with Docker as `packages/messaging/tests/conftest.py` does. Follow
  "Testing without tautologies": assert observable behavior, use literal
  expected values, mock only boundaries you do not own.

## Service runtime contract

- Listen on `0.0.0.0:8000` inside the container. Only the gateway is
  published to the host. `GET /health/live` never touches dependencies;
  `GET /health/ready` checks the database and required dependencies
  (`agentos_service_kit.health_router`).
- Install `CorrelationIdMiddleware`, `install_error_handlers` and
  `configure_logging("<module>")`. Errors use the envelope and codes in
  [`contracts/http/common/v1/components.yaml`](contracts/http/common/v1/components.yaml).
- Public routes keep their full path (`/api/v1/registry/...`); the gateway
  forwards the manifest's `routes` prefixes unchanged. Service-to-service
  routes live under `/internal/v1/...` and the gateway never exposes them.
- Authorization: build one `Auth(TokenVerifier(...), ModuleManifest.load(...),
  EntitlementClient(...))` and protect every route with
  `Depends(auth.require("<module>.<action>"))` or
  `auth.require_service({...})` for internal routes. Workers re-check
  entitlements before acting for a tenant. See
  [`contracts/auth/README.md`](contracts/auth/README.md).
- Environment (Compose sets these):

| Variable | Value |
| --- | --- |
| `AGENTOS_ENV` | `development` or `production` |
| `AGENTOS_MODULE_ID` | module id |
| `AGENTOS_SECRETS_DIR` | `/run/agentos` (files `db_password`, `service_secret`, `broker_password`) |
| `AGENTOS_DATABASE_HOST` / `_PORT` / `_NAME` / `_USER` | `postgres` / `5432` / `<id_underscored>` / `<id_underscored>` |
| `AGENTOS_NATS_URL` | `nats://nats:4222` (broker user = module id) |
| `AGENTOS_IDENTITY_URL` | `http://identity:8000` (JWKS at `/internal/v1/jwks`, service tokens at `/internal/v1/service-tokens`) |
| `AGENTOS_LICENSING_URL` | `http://licensing:8000` |
| `AGENTOS_LOG_LEVEL` | `INFO` |

## Events

- Publish only the events your manifest lists. Write them with
  `agentos_messaging.outbox.enqueue` in the same transaction as the state
  change; run `OutboxRelay` in the API or worker process.
- Connect with `JetStreamBroker.connect(url, service_id=<module id>,
  user=<module id>, password=<broker_password>)`; the broker only accepts
  that module's inbox prefix. Unit tests use
  `agentos_messaging.testing.InMemoryBroker`.
- Consume with `JetStreamBroker.consume(ref, handler, ...)`; one durable
  consumer per module and event (`<module>__<type>_v<n>`). Make handlers
  idempotent with `outbox.claim` on the inbox table in the handler's
  transaction. The broker rejects subjects your manifest does not list.

## Docker and Compose

- Dockerfile: follow `infrastructure/bootstrap/Dockerfile`. Build context is
  the repository root, copy only the needed paths (`packages/<pkg>`,
  `<module>/`, and `contracts/modules/catalog.json` if you need the catalog),
  base `python:3.13-slim-bookworm`, `uv` from `ghcr.io/astral-sh/uv:0.13.17`,
  `uv sync --frozen --no-dev --no-editable`, run as uid `10001`, no shell
  scripts as entrypoints.
- `<module>/compose.yaml` defines `<module>-migrate` (one-shot, depends on
  `postgres-provision`), `<module>` (depends on its migrate job and
  `nats-provision`, healthcheck on `/health/ready`) and optionally
  `<module>-worker`. Mount the secrets volume read-only with
  `volume: {subpath: <module>}` at `/run/agentos`, and redeclare
  `volumes: {secrets: {}}`. Optional modules put every service in
  `profiles: [<profile>]`. The lead adds the include line to the root
  `compose.yaml`.
- Infrastructure services (lead): `secrets-init`, `postgres`,
  `postgres-provision`, `nats`, `nats-provision`. Provisioning creates the
  secret files (uid `10001`, mode `0400`), database, role and broker user for
  every module in the catalog, so a module released later only needs its own
  containers and a licence grant. Roles cannot connect to other databases.
  `identity/service_clients.json` is rewritten when modules are added;
  identity re-reads it when its modification time changes. `nats-provision`
  reloads the broker configuration through the NATS system account, so new
  broker users apply without a restart. A stack created before the system
  account existed needs one `docker compose restart nats`.
- Commands: `make up` (Core), `make up PROFILES="finops ingestion"`,
  `make up PROFILES="*"`, `make ps`, `make down`, `make reset` (deletes data
  and secrets), `make check` (all Python projects).

## Delivery

- Keep commits small, use Conventional Commit messages
  (`feat(registry): ...`), and keep PR descriptions short: what changed,
  contract requests, how it was verified, known gaps.
- Do not deploy, publish to external stores, buy anything or merge to `main`.
- Pull requests run only the CI jobs their changed paths affect (rules and
  tests in [`infrastructure/ci`](infrastructure/ci/README.md)); pushes to
  `main` and `integration` run everything. `CI result` is the one check to
  require.
