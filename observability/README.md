# observability

Optional module (profile and entitlement `observability`). It keeps its own
projections of sessions, runs and usage records and serves filters, details,
trends, success rate and p95 latency with denominators, data freshness, and
drill-down from every aggregate to the usage records behind it.

## Interfaces

- HTTP: [`contracts/http/observability/v1/openapi.yaml`](../contracts/http/observability/v1/openapi.yaml)
  (regenerate with `uv run agentos-observability openapi --output ../contracts/http/observability/v1/openapi.yaml`;
  a unit test fails when it drifts). Reads need `observability.read` (viewer),
  backfills `observability.backfill.run` (admin); both are licensed.
- Consumes `session.imported.v1` (ingestion), `run.completed.v1` (runtime),
  `usage.recorded.v1` (runtime, ingestion) and `usage.attributed.v1` (ingestion: stored
  usage of the listed sessions moves to their new agent), one durable consumer each.
  Publishes nothing. Session and run summaries never create usage or cost.
- Calls identity (JWKS, service token), licensing (entitlement decisions) and,
  for backfills, the source modules' usage exports.

## Projections

| Table | Key | Rule |
| --- | --- | --- |
| `runs` | `(tenant_id, run_id)` | first `run.completed.v1` wins; duration = `finished_at - started_at` |
| `sessions` | `(tenant_id, session_id)` | a higher `revision` replaces the row; equal or lower is ignored |
| `usage_records` | `(tenant_id, usage_id)` | first wins unless a later delivery reports a strict subset of its missing token categories; live, replay, reimport and backfill converge |
| `telemetry_sources` | `(tenant_id, source)` | first/last event time and last receipt per source |

Events are recorded in the inbox per consumer, so redelivery is a no-op.
Unknown producers and invalid payloads are dead-lettered. Projections store
identifiers, counts, times, models and token counts only, never prompts,
outputs, tool arguments or raw paths (`project_label` is the redacted label).

## Metrics

- Filters: `from`/`until` (UTC, `[from, until)`, default last 30 days, at most
  400 days), `agent_id`, `source` (`native`, `claude_code`, `codex`),
  `provider`, `model`, `status` (run status). The window applies to run and
  session start and usage time. `status` selects runs and their usage;
  sessions have no status and drop out when it is set.
- Success rate = succeeded / (succeeded + failed + timed_out); cancelled runs
  are shown but excluded. Rates are decimal strings with 4 places (half-even)
  and always come with `success_rate_denominator`; with no runs the rate is
  `null`, not `0`.
- p95 latency is the nearest-rank percentile (an observed duration), with
  `latency_samples`; `null` with no runs.
- Missing telemetry vs zero activity, per source: `no_telemetry` until the
  first event from that source was received for the workspace, `idle` when
  telemetry exists but the window has nothing, `active` otherwise. Trend
  buckets are `no_telemetry` before the first event, `partial` on days with
  skipped (unlicensed) events not yet recovered, else `observed`.
- Run details list `missing_usage_ids` (reported by the run, not received);
  session details are `incomplete` while fewer usage records arrived than the
  import reported.
- `usage.recorded.v1` 1.1: a `null` token category, or one listed in
  `missing_categories`, was not reported and is stored as `null`, never `0`.
  A record missing a billable category (`input_uncached`, `cache_read`,
  `cache_write`, `output`) has `telemetry: incomplete` and its
  `missing_categories`; a missing `reasoning` count alone does not. Aggregates
  report `incomplete_records` next to `records` (token totals sum reported
  counts only), `GET /usage-records?telemetry=incomplete` drills down to them,
  and run and session details are `incomplete` while a linked record is.
- Every trend bucket and breakdown row carries a `drilldown` query for
  `GET /usage-records`.
- Freshness: request time, oldest consumer heartbeat, last receipt for the
  workspace, and whether skipped days make the window partial.

## Licensing, skipped periods and backfill

- The consumers ask licensing for every event's tenant. Unlicensed tenants are
  skipped and counted per stream (`sessions`, `runs`, `usage`), UTC day and
  reason; the consumers never block. Licensing outages are retried by the
  broker, then recorded as `licensing_unavailable`.
- Revocation stops new projection at the next event and denies reads
  (`403 module_not_licensed`); stored data is kept.
- `POST /backfills` (admin, window in the past) queues a backfill of usage
  records from the sources' usage exports, using the same insert as live
  events. A complete run marks skipped usage days recovered. Session and run
  history have no export contract yet, so their skipped days stay pending and
  the data stays `partial`.
- Backfill reads each source's usage export, `exportUsageForService` in
  `contracts/http/ingestion/v1/openapi.yaml` (runtime exposes the same path and
  shape): `GET /internal/v1/tenants/{tenant_id}/usage?occurred_from&occurred_to&limit&cursor[&since_boundary]`
  with an observability service token, returning `UsagePage {items, next_cursor,
  snapshot {boundary, as_of}, coverage}`, 1,000 records per page (the contract
  maximum).
- `mode: incremental` (default) passes `since_boundary` = the highest
  `snapshot.boundary` of an earlier complete export of a window that contains
  the requested one, so only usage recorded after it is read again; `full`
  re-reads the whole window. A source whose `coverage.complete` is false ends
  `incomplete` with its `coverage_reasons` and saves no checkpoint, so the next
  incremental run resumes from the last complete export.
- A source that answers `403 module_not_licensed` (the tenant is not licensed
  for that source module, for example `runtime`) ends `not_licensed` with
  `error: module_not_licensed` and coverage reason
  `source_not_licensed:<source>`. It has nothing this tenant may read, so it
  does not keep the backfill from `completed` or the covered skipped days from
  being recovered. Other 403s, 5xx, timeouts and invalid pages stay
  `unavailable` (`http_<status>`, `unreachable`, `invalid_response`).

## Configuration

| Variable | Default |
| --- | --- |
| `AGENTOS_SECRETS_DIR` | `/run/agentos` (`service_secret`, `broker_password`, `db_password`) |
| `AGENTOS_DATABASE_HOST` / `_PORT` / `_NAME` / `_USER` | `postgres` / `5432` / `observability` / `observability` |
| `AGENTOS_NATS_URL` | `nats://nats:4222` |
| `AGENTOS_IDENTITY_URL`, `AGENTOS_LICENSING_URL` | `http://identity:8000`, `http://licensing:8000` |
| `AGENTOS_OBSERVABILITY_USAGE_SOURCES` | `ingestion=http://ingestion:8000,runtime=http://runtime:8000` |
| `AGENTOS_OBSERVABILITY_MAX_WINDOW_DAYS` | `400` |

## Run and test

```bash
uv run agentos-observability migrate|api|worker
uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest
```

Integration tests need `AGENTOS_TEST_DATABASE_URL` (PostgreSQL 17 admin URL)
and Docker for a throwaway `nats:2.11-alpine`; without them they are skipped.
In the stack: `make up PROFILES=observability` after the lead adds
`observability/compose.yaml` to the root include.
