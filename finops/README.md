# finops

Optional module (profile and entitlement `finops`). It turns `usage.recorded.v1`
into cost lines priced from the workspace's own effective-dated price tables,
keeps the applied rate version on every line, tracks advisory monthly budgets,
and reprices with an audit trail. Estimates are not invoices.

## Interfaces

- HTTP: [`contracts/http/finops/v1/openapi.yaml`](../contracts/http/finops/v1/openapi.yaml)
  (regenerate with `uv run agentos-finops openapi --output ../contracts/http/finops/v1/openapi.yaml`;
  a unit test fails when it drifts). Every route is a licensed manifest action.
- Consumes `usage.recorded.v1` (from `runtime` and `ingestion`),
  `usage.attributed.v1` (ingestion: imported sessions moved to another agent; their stored
  cost lines follow and the affected months' budgets are re-evaluated) and
  `license.changed.v1`. Publishes nothing.
- Breakdowns group by `team`, `agent`, `model`, `provider`, `source`, `session` (the
  imported tool's session id; native lines have an empty key) or `date`.
- Calls identity (JWKS, service token), licensing (entitlement decisions) and,
  for backfills, the source modules' usage exports (see "Backfill").

## Money and rounding rules

1. Rates are decimal strings per one million tokens, per token category
   (`input_uncached`, `cache_read`, `cache_write`, `output`), at most 10
   decimals. A missing category rate means "no price", never zero.
2. A cost line is `sum(tokens x rate / 1,000,000)` computed exactly with
   `Decimal` (60 digits), then rounded once to 12 decimals, half-even.
   Reasoning tokens are part of output and are not billed twice.
3. Totals and breakdowns add stored line amounts (`NUMERIC(24,12)`) with no
   further rounding. JSON carries decimal strings without trailing zeros;
   rounding for display is the client's job.
4. Each line has a basis: `provider_reported` (the provider's own figure in
   its own currency, wins when present and is never repriced), `estimated`
   (price table), or `unpriced` (counted, never guessed, with an
   `unpriced_reason`: `missing_tokens:<categories>`, `no_price_version` or
   `no_rate:<category>`).
5. `usage.recorded.v1` 1.1: a `null` token category, or one listed in
   `missing_categories`, was not reported and is stored as `null`, never `0`.
   A line missing a billable category (`input_uncached`, `cache_read`,
   `cache_write`, `output`) is `unpriced` with reason
   `missing_tokens:<categories>`: comma-separated in that order, for example
   `missing_tokens:cache_read,cache_write`, decided before any price lookup.
   A missing `reasoning` count alone does not block pricing. Summaries,
   budgets and repricing audits count `missing_token_records` and
   `missing_rate_records` separately.
6. A later delivery of the same usage key replaces the line only when its
   missing categories are a strict subset of the stored ones: a complete
   record upgrades a partial line, and nothing downgrades a line.

Acceptance example: USD 2 (uncached input) and USD 8 (output) per million;
1,000 + 250 tokens cost exactly `0.004`.

## Prices, repricing and budgets

- Price versions are immutable. The version for a usage time is the latest
  `effective_from <= occurred_at`; a correction for the same date gets the next
  revision. The label (`provider/model@YYYY-MM-DD#rN`) is stored as the line's
  `rate_version`.
- List prices: with `AGENTOS_FINOPS_LIST_PRICES=on` (the Compose default), the
  worker gives each model that has usage but no price version of the tenant's
  own the public API list price from `adapters/list_prices.json` (Anthropic,
  OpenAI and Google models from [genai-prices](https://github.com/pydantic/genai-prices),
  MIT, base tier), then reprices its lines with an audit record. `github-copilot`
  usage is matched against every vendor's list, an API-equivalent estimate.
  Versions are created by `00000000-0000-4000-8000-00000000f1a5`; a tenant's
  own version for the model always takes precedence, and models it already
  prices are never touched.
- New prices do not change existing lines. `POST /repricings` (admin) reprices
  estimated and unpriced lines in a window, records old and new values per
  changed line, and returns before/after totals.
- Monthly budgets (UTC months) are advisory: scope `tenant`, `team`, `agent`,
  `model` or `source`, thresholds in percent (default 50/80/100). Crossings are
  recorded once per budget, month and threshold. Nothing is ever blocked.
- Teams come from agent-to-team allocations (`PUT /allocations/{agent_id}`);
  breakdowns use the current allocation, unallocated agents show as
  `unassigned`.

## Licensing, skipped periods and backfill

- The shared consumer asks licensing for each event's tenant. Unlicensed
  tenants are skipped and counted per tenant, UTC day and reason in
  `skipped_periods`; the consumer never blocks. A licensing outage is retried
  by the broker, then recorded as `licensing_unavailable`.
- Revocation stops new work at the next event or request and denies reads
  (`403 module_not_licensed`); stored data is kept.
- After a grant, an admin queues `POST /backfills` for a window. The worker
  re-checks the license before and during the run and reads each source's
  usage export page by page. Backfilled usage goes through the same insert as
  live events, keyed by `(tenant_id, usage_id)`, so replay, reimport, overlap
  and repeated backfills converge on one line. A run that reads every source
  completely marks the covered skipped days as recovered; otherwise it ends
  `partial` with per-source status, and `freshness.partial` stays true.
- Backfill reads each source's usage export, `exportUsageForService` in
  `contracts/http/ingestion/v1/openapi.yaml` (runtime exposes the same path and
  shape): `GET /internal/v1/tenants/{tenant_id}/usage?occurred_from&occurred_to&limit&cursor[&since_boundary]`
  with a finops service token, returning `UsagePage {items, next_cursor,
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
| `AGENTOS_DATABASE_HOST` / `_PORT` / `_NAME` / `_USER` | `postgres` / `5432` / `finops` / `finops` |
| `AGENTOS_NATS_URL` | `nats://nats:4222` |
| `AGENTOS_IDENTITY_URL`, `AGENTOS_LICENSING_URL` | `http://identity:8000`, `http://licensing:8000` |
| `AGENTOS_FINOPS_USAGE_SOURCES` | `ingestion=http://ingestion:8000,runtime=http://runtime:8000` |
| `AGENTOS_FINOPS_MAX_WINDOW_DAYS` | `400` |

## Run and test

```bash
uv run agentos-finops migrate|api|worker
uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest
```

Integration tests need `AGENTOS_TEST_DATABASE_URL` (PostgreSQL 17 admin URL)
and Docker for a throwaway `nats:2.11-alpine`; without them they are skipped.
In the stack: `make up PROFILES=finops` after the lead adds `finops/compose.yaml`
to the root include.
