# Governance

Optional module (`profile` and `entitlement`: `governance`). Owns approval policies, approval
requests bound to one exact agent version, reviewer decisions, a tenant-scoped audit trail and
the synchronous decision API that protected actions call on the request path.

Contract: [`contracts/http/governance/v1/openapi.yaml`](../contracts/http/governance/v1/openapi.yaml).
Publishes `approval.decided.v1`; consumes `agent.version.published.v1` and `evaluation.completed.v1`.

## Rules

- A request names `(agent_id, agent_version, action, scope)` and optionally the content digest.
  An approval never carries over to another version: a newly published version needs its own
  request and decision.
- The reviewer must differ from the requester (`403 forbidden` otherwise).
- Approving requires the version to be published (`412 version_not_published`), a matching digest
  (`412 digest_mismatch`) and, when the most specific enabled policy (exact scope before `*`)
  sets `require_passing_evaluation`, a passing latest result of the suite for that exact version
  (`412 evaluation_missing` / `evaluation_failed`). A blocked attempt is audited.
- Approved requests can be revoked. Every decision is audited and published through the outbox.
  Events and audit details carry identifiers only, never justifications or notes.

## Who requires approval

Whether a tenant requires approval for an action is a Core setting (brief section 6), read
through the `ApprovalRequirements` port:

- `identity` (default): `GET {identity}/internal/v1/tenants/{tenant_id}/approval-requirements`
  returning `{"tenant_id": "...", "required_actions": ["agent.distribute"]}`. Proposed to Core; not
  implemented there yet.
- `static`: development stand-in, `AGENTOS_GOVERNANCE_STATIC_REQUIREMENTS='{"<tenant id>":
  ["agent.distribute"]}'`. Refused when `AGENTOS_ENV=production`.

## Request-path decision

`POST /internal/v1/decisions` (service tokens of runtime, distribution, marketplace, registry).
Tenants without the rule get `allowed: true, reason: not_required` without a licence or database
lookup. Otherwise an unreachable Core or licensing answers `503`, an inactive licence
`governance_unlicensed`, and only an approved exact-version match is `allowed: true`.
`agentos_governance.client.ApprovalGate` is the caller-side reference: it reads the Core setting
first, calls governance only when required and denies on any error, timeout or missing
deployment.

## Run

```bash
uv sync
uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest
AGENTOS_TEST_DATABASE_URL=postgresql+psycopg://postgres:<password>@127.0.0.1:<port>/postgres uv run pytest
uv run agentos-governance api|worker|migrate
```

Integration tests create a throwaway database per test and start `nats:2.11-alpine` in Docker.
In the stack: `make catalog`, add `governance/compose.yaml` to the root include locally and
`make up PROFILES=governance`.
