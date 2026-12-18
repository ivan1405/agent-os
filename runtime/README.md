# Runtime

Executes an exact published agent version and owns native model usage. Optional module
(profile and entitlement `runtime`). Contract: `contracts/http/runtime/v1/openapi.yaml`.

## What it guarantees

- **Exact versions.** A run names `agent_id` and an integer `agent_version`; there is no
  `latest`. Registry's launch check (`GET /internal/v1/agents/{id}/versions/{v}/launch`,
  proposed) decides access and returns the immutable snapshot and digest, which the run stores.
  Withdrawn or unpublished versions are denied (`403`, issue `version_withdrawn`).
- **Approvals (fail closed).** Core's setting
  (`GET {identity}/internal/v1/tenants/{id}/approval-requirements`) says whether the tenant
  requires approval of `agent.execute`. Only then runtime asks governance
  (`POST /internal/v1/decisions`, exact version and digest) and continues only on
  `allowed: true`. Unknown requirements or an unreachable governance deny. The worker repeats
  access and approval checks before the first step.
- **Idempotency.** `Idempotency-Key` is scoped to tenant and caller. A repeated key returns the
  original run and never queues a second run or provider request; another body returns `409`.
- **No blind retries.** Each model step is committed as `dispatched` before the provider call.
  A worker that finds a dispatched step after a crash marks it `unknown` and fails the run with
  `provider_outcome_unknown`; it never calls the provider again. Provider errors are not retried.
- **Limits.** Timeout, output tokens, steps and tool calls are bounded per version. The only
  tool is the built-in `catalog.search` over seeded synthetic products (JSON Schema validated,
  2 s, at most 5 results), and only if the version approves it. Uploaded code is never run.
- **Usage.** Each model step records a usage row (stable `usage_id`
  `native:{run_id}:step_{n}`, exact agent/version, Decimal cost, `pricing_status`,
  `rate_version`) and writes `usage.recorded.v1` to the outbox in the same transaction; the
  terminal transition writes `run.completed.v1`. The worker relays the outbox to NATS.
  Tokens a provider did not report stay `null` (never 0), are listed in `missing_categories`
  and leave the record unpriced. `GET /api/v1/runtime/usage` and
  `GET /internal/v1/tenants/{id}/usage` (finops, observability) export the records in
  ingestion's `UsagePage` shape: a per-tenant `sequence` committed in order, a fixed
  `snapshot.boundary`, `since_boundary` for incremental exports and signed, tenant-bound cursors.
- **Local inference.** `local` models (`deterministic`, `sim-small`, `sim-large`) run in-process,
  so runtime executes without model-gateway or keys; results are labelled `simulated`. Live
  providers go through model-gateway (optional dependency).

## Processes

| Command | Purpose |
| --- | --- |
| `agentos-runtime api` | HTTP API on `0.0.0.0:8000` |
| `agentos-runtime worker` | Executes queued runs and relays the outbox to NATS |
| `agentos-runtime migrate` | Alembic upgrade (`alembic.ini`, `migrations/`) |
| `agentos-runtime healthcheck` | Probes `/health/ready` |

## Configuration

| Variable | Default |
| --- | --- |
| `AGENTOS_REGISTRY_URL`, `AGENTOS_GOVERNANCE_URL`, `AGENTOS_MODEL_GATEWAY_URL` | `http://<module>:8000` |
| `AGENTOS_RUNTIME_LOCAL_INFERENCE` | `builtin`; `model-gateway` sends `local` models to model-gateway too |
| `AGENTOS_RUNTIME_REQUIREMENTS_SOURCE` | `identity`; `static` reads `AGENTOS_RUNTIME_STATIC_REQUIREMENTS` (`{"<tenant>": ["agent.execute"]}`, development only) |
| `AGENTOS_RUNTIME_RATE_CARD` | bundled synthetic rate card (`data/rates.json`) |
| `AGENTOS_RUNTIME_WORKER_CONCURRENCY` | `4` |

Secrets are read from `/run/agentos` (`service_secret`, `broker_password`, `db_password`).

## Development

```sh
uv sync
uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest
```

Integration tests need PostgreSQL 17 (`AGENTOS_TEST_DATABASE_URL`, an admin URL; each run
creates and drops its own database) and NATS 2.11 (`AGENTOS_TEST_NATS_URL`). Without them those
tests skip. Registry, identity requirements and governance are fakes implementing the proposed
contracts (`tests/fakes.py`).
