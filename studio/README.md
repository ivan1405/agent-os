# Studio

Authoring of native agents (brief §3.6, workflow 2). Optional module: profile and entitlement
`studio`. Contract: `contracts/http/studio/v1/openapi.yaml`.

- **Drafts** hold name, description, instructions, model choice (`provider`, `model`,
  non-secret `parameters`), approved tools, input schema, test inputs and registry visibility.
  Builders and admins of the tenant can read and edit every draft of the tenant; drafts of other
  tenants answer 404.
- **Safe concurrent edits**: every draft response carries `ETag: "<revision>"`. `PATCH` and
  `revert` require `If-Match` (428 without it, 412 when the draft changed since it was read).
- **No credentials**: a draft whose fields look like a credential (provider keys, tokens, private
  keys, `password=...`) is rejected with 422 and the offending field path; the value is never
  stored, logged or echoed.
- **Validation** (`GET` draft `validation`, `POST .../validate`): required fields, configured
  providers (`local` models `deterministic`, `sim-small`, `sim-large`), bounded parameters
  (`temperature`, `max_output_tokens`, `timeout_ms`), approved tool ids (runtime's built-in
  `catalog.search` by default), a JSON Schema object input schema and test inputs that match it.
  Incomplete drafts can be saved; only valid drafts publish.
- **Publishing** (`POST .../publish`, `Idempotency-Key` required) sends an immutable snapshot to
  the registry (`POST /internal/v1/agents/{agent_id}/versions`), registering the native agent on
  the first publish (`POST /internal/v1/agents`). Studio records the request (key and exact
  registry body) before calling the registry and uses a derived registry idempotency key, so a
  retry after a timeout or 503 publishes once; the same key returns the same version (200).
- **Revert** (`POST .../revert {"version": n}`) restores the stored content of version `n` as a
  new draft revision and publishes it as a new version; history is never rewritten.
- Editing never needs runtime or the registry; only publish and revert answer 503 while the
  registry is unreachable.

## Process

`agentos-studio api` (port 8000) and `agentos-studio migrate` (Alembic). Configuration:
`AGENTOS_DATABASE_*`, `AGENTOS_IDENTITY_URL`, `AGENTOS_LICENSING_URL`, `AGENTOS_REGISTRY_URL`,
`AGENTOS_STUDIO_PROVIDERS` (default `local,openai,anthropic`) and `AGENTOS_STUDIO_TOOLS`
(default `catalog.search`). Secrets come from `/run/agentos` (`service_secret`, `db_password`).

## Development

```bash
uv sync
uv run ruff format --check . && uv run ruff check . && uv run mypy src
AGENTOS_TEST_DATABASE_URL=postgresql+psycopg://... uv run pytest
```

Integration tests need a PostgreSQL 17 database (they create and drop their own); the registry
is a contract fake in `tests/fakes.py`.
