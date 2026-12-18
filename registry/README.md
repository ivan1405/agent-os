# Registry (Core)

Canonical catalog of the agents a tenant has: native agents built in Studio and external or partner
agents registered by hand or from an A2A Agent Card. It owns owners, teams, tags, provenance,
lifecycle, visibility, access grants and immutable published versions, and it is the only place
that decides who may view, launch, manage or publish an agent.

Contract: [`contracts/http/registry/v1/openapi.yaml`](../contracts/http/registry/v1/openapi.yaml).
Events (outbox, same transaction as the change): `agent.registered.v1`, `agent.updated.v1`,
`agent.version.published.v1`, `agent.version.withdrawn.v1`.

## Rules

- Every row and query is scoped by `tenant_id`; another tenant's ids answer `404`.
- Visibility: `private` (owner, `manage` grantees, admins), `restricted` (plus explicit grantees),
  `tenant` (every member). `manage` requires owner, a `manage` grant or the admin role.
- A version is an immutable snapshot (instructions, model, tools, input schema, pricing
  reference, endpoint, capabilities) with a SHA-256 digest of its canonical JSON. Versions are
  numbered per agent and never edited; withdrawal keeps the row for history and makes
  `POST /internal/v1/access-checks` deny launch (`version_withdrawn`).
- Private instructions are only returned by `GET /internal/v1/agents/{id}/versions/{n}`.
  Public responses, the catalog export and events carry `has_instructions` instead.
- A2A Agent Cards (JSON upload, at most 64 KiB) are validated, sanitized and stored as a proposal
  with warnings; nothing is registered until a builder approves it. Text taken from a card stays
  flagged in `provenance.untrusted_fields` until someone edits that field. The raw card is not kept.
- Registration does not prove the platform can call an external agent: `execution.endpoint_verified`
  stays `false`.

## Run

```bash
uv sync
uv run agentos-registry migrate   # Alembic upgrade head
uv run agentos-registry api       # 0.0.0.0:8000
```

In the stack: `make catalog`, add `- registry/compose.yaml` to the root include locally, then
`make up`. Services: `registry-migrate` (one shot) and `registry`.

## Checks

```bash
uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest
```

Integration tests need PostgreSQL and Docker (they start NATS 2.11 themselves):

```bash
docker compose -p agentos-registry-tests -f tests/compose.yaml up -d --wait
AGENTOS_TEST_DATABASE_URL=postgresql+psycopg://postgres:test@127.0.0.1:55432/postgres uv run pytest
docker compose -p agentos-registry-tests -f tests/compose.yaml down
```
