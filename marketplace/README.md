# Marketplace (optional: profile and entitlement `marketplace`)

Private marketplace of approved agent versions: builders list agents they manage in the
registry, members search and filter listings, inspect a version and get an authorized launch
hand-off. Works with Core alone (no Studio or Runtime needed).

Contract: [`contracts/http/marketplace/v1/openapi.yaml`](../contracts/http/marketplace/v1/openapi.yaml).
Consumes `agent.registered.v1`, `agent.updated.v1`, `agent.version.published.v1`,
`agent.version.withdrawn.v1` and `approval.decided.v1`; publishes nothing.

## How it stays correct

- **Projection.** `agent_projections` mirrors registry agents (metadata, grants, version summaries;
  never instructions). The worker runs an initial sync over `GET /internal/v1/catalog/agents`,
  then consumes registry events (an event is a notification: the worker re-reads
  `GET /internal/v1/agents/{id}` and applies it if the revision is newer), plus a periodic resync
  (`AGENTOS_MARKETPLACE_RESYNC_SECONDS`, default 300). A deployment started after the registry
  already has agents sees them. Event handling is idempotent through `event_inbox`.
- **Visibility.** A listing is shown only if the agent is visible to the caller (same rules as the
  registry), its lifecycle is `active` or `deprecated` and the offered version (pin or latest) is
  `published`. Other tenants' ids answer `404`.
- **Registry decides.** Publish and withdraw need `manage` and launch needs `launch` from
  `POST /internal/v1/access-checks` at request time, so a stale listing never exposes a withdrawn or
  restricted version. A launch denial also refreshes that agent's projection. If the registry is
  down, decisions answer `503` while discovery keeps working.
- **Listing approval (`agent.list`).** For tenants whose Core setting
  (`GET {identity}/internal/v1/tenants/{id}/approval-requirements`) lists `agent.list`, publishing
  a listing and every launch ask governance `POST /internal/v1/decisions` for the exact version and
  digest: `allowed: false` answers `403`, governance or Core unreachable answers `503`. Other
  tenants never call governance. The worker also consumes `approval.decided.v1`: a `revoked`
  decision (scope `general`) with `action: agent.list` withdraws the listing offering that version
  (`withdrawal_reason: approval_revoked`); decisions without `action` are left to the launch check.
  `AGENTOS_APPROVAL_REQUIREMENTS=static` with `AGENTOS_APPROVAL_STATIC` fakes the Core setting.
- **Entitlements.** The API checks the `marketplace` entitlement on every user-facing read and
  write. The worker deliberately does not re-check it, so this module is an exception to the
  AGENTS.md rule that workers re-check entitlements. Projections (initial sync, registry events,
  periodic resync) keep running for every tenant, so the data is already consistent when a tenant
  is licensed again. Withdrawals on revoked `agent.list` approvals are safety actions and always run.
- **Hand-off.** `POST /listings/{id}/launch` returns the authorized version and digest and where to
  run it (`runtime` for native agents, the declared endpoint for external and partner agents). It
  does not execute anything.

## Run

```bash
uv sync
uv run agentos-marketplace migrate
uv run agentos-marketplace api      # 0.0.0.0:8000
uv run agentos-marketplace worker   # sync + event consumers
```

In the stack: `make catalog`, add `- marketplace/compose.yaml` to the root include locally, then
`make up PROFILES=marketplace`. Services: `marketplace-migrate`, `marketplace`, `marketplace-worker`.

## End-to-end stack

`tests/e2e/run.sh` boots the real infrastructure (secrets, PostgreSQL 17, NATS 2.11 with
provisioned users), the registry and marketplace images, and test stubs for identity and licensing
(`tests/e2e/stubs.py`, until those modules land). It seeds the registry first, starts marketplace
afterwards and checks over HTTP: workflow 1, tenant isolation in both modules, late initial sync,
launch hand-off, withdrawn-version denial and event delivery. It provisions from a generated
`tests/e2e/catalog.json` mounted into the bootstrap jobs, so the committed catalog is untouched.
`KEEP=1` leaves the stack (project `agentos-e2e-b`) running.

## Checks

```bash
uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest
```

Integration tests use real PostgreSQL and NATS (started by the tests) and a registry fake built
from the registry contract (its responses and events are validated against the contract in the
unit tests):

```bash
docker compose -p agentos-marketplace-tests -f tests/compose.yaml up -d --wait
AGENTOS_TEST_DATABASE_URL=postgresql+psycopg://postgres:test@127.0.0.1:55433/postgres uv run pytest
docker compose -p agentos-marketplace-tests -f tests/compose.yaml down
```
