# Evaluations

Optional module (`profile` and `entitlement`: `evaluations`). Owns datasets of test cases per
agent, versioned deterministic checks, evaluation runs, pass rates, case-level results and version
comparisons.

Contract: [`contracts/http/evaluations/v1/openapi.yaml`](../contracts/http/evaluations/v1/openapi.yaml).
Publishes `evaluation.completed.v1` (`suite_id` is the dataset id, `evaluation_id` the run id);
consumes `agent.version.published.v1` to know published versions and their digests.

## Checks

Checks are identified by `kind@version` and never change once released; a new behaviour is a new
version. Issues name the field and the reason (`mismatch`, `missing`, `not_text`,
`not_json_object`), never output content.

- `exact_match@1`: `{"expected": "text", "trim": true, "case_sensitive": true}`.
- `structured_fields@1`: `{"fields": {"refund.amount": 42.5}}`. Reads a JSON object or text
  holding one; dotted paths; numbers compare as decimals; booleans are not numbers.

## Runs

- `supplied` (default): the caller sends outputs per case. Runtime is never called. A case
  without an output is `errored`. Outputs are scored, then kept only as a sha256 digest.
- `live`: evaluations executes the exact published version per case through runtime
  (`POST {runtime}/internal/v1/executions`, proposed). Needs an admin (`evaluations.run.live`),
  the tenant's `runtime` entitlement, a published version and `authorize_live_execution: true`.
  A case runtime cannot answer is `errored`; unreachable runtime or licensing returns `503` and
  records nothing. `AGENTOS_RUNTIME_URL=` (empty) disables live runs.

Outcome: `failed` if any case failed, else `error` if any errored, else `passed`. `pass_rate` is
passed / total as a 4-decimal string. Comparisons use the latest run of each version on the
dataset and classify every case as `regressed`, `fixed`, `still_passing`, `still_failing`,
`added` or `removed`. Adding or archiving a case increments the dataset revision; runs record it.

`examples/refund-triage.json` is a synthetic dataset with supplied outputs for versions 1 and 2.
Its gift-card case deliberately fails on version 2, which the regression test asserts.

## Run

```bash
uv sync
uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest
AGENTOS_TEST_DATABASE_URL=postgresql+psycopg://postgres:<password>@127.0.0.1:<port>/postgres uv run pytest
uv run agentos-evaluations api|worker|migrate
```

Integration tests create a throwaway database per test and start `nats:2.11-alpine` in Docker.
In the stack: `make catalog`, add `evaluations/compose.yaml` to the root include locally and
`make up PROFILES=evaluations`.
