# Distribution

Optional module (Compose profile and entitlement `distribution`). It exposes approved agent
versions through an authenticated MCP server. It also manages per-tenant channel configurations
for ChatGPT, Claude, Microsoft 365 Copilot (Copilot Studio) and custom MCP clients.

- MCP: official Python SDK (`mcp`), Streamable HTTP, stateless, JSON responses, at `/mcp/v1`.
  The gateway forwards the `/mcp` prefix. The module schema requires a sub-path, so the
  endpoint is `/mcp/v1`.
- REST: `/api/v1/distribution/...`, contract in
  [`contracts/http/distribution/v1/openapi.yaml`](../contracts/http/distribution/v1/openapi.yaml).
- Channel setup guides: [`docs/`](docs/README.md).

## MCP tools

| Tool | What it does |
| --- | --- |
| `list_agents` | Versions with an active channel in the caller's tenant that registry reports as `published` and, if the tenant requires it, governance approves for scope `mcp`. A channel-bound credential sees only its version. |
| `invoke_agent` | Starts a run of one exact version through runtime's `createRunForService`, on behalf of the caller's user. Checks again: credential, channel, publication, registry's launch access check, approval and digest. Arguments must match that version's input schema. Input, schema and output sizes are bounded. Runtime queues runs; the tool waits up to 20 s for a final state, then returns the current one. |
| `get_run_status` | Status of a run started by the same caller in the same tenant. |

Every request is authenticated before the SDK sees it. Every tool call writes an audit record.
Records hold identifiers, outcome, reason, byte counts and durations; they never hold arguments,
outputs, prompts, tokens or paths. Anticipated failures return an MCP tool error such as
`approval_missing: ...`. Authentication failures return HTTP `401`/`403` with the common error
envelope.

## Credentials

- **Agent OS sessions**: `Authorization: Bearer <access token>`, verified against identity's JWKS.
  Requires the `distribution.mcp.use` action (viewer).
- **Local test credentials** (`aosmcp_` + 43 characters): tenant-scoped, optionally bound to one
  channel, expire (default 30 days, at most 90), and can be revoked. Only a SHA-256 hash and a
  display prefix are stored; the token is shown once. Send it as `Authorization: Bearer ...` or
  `X-API-Key: ...`. They are off when `AGENTOS_ENV=production` unless
  `AGENTOS_DISTRIBUTION_LOCAL_CREDENTIALS=true`. They are not a production authorization
  integration.
- **Runs act for a user**: a session's user and role, or a credential's issuer with the role
  `distribution.credentials.manage` requires (admin). Registry's `checkAccess` (`launch`) and
  runtime's `createRunForService` check access as that user. Registry versions and agents are
  read with `getInternalVersion` and `getInternalAgent`; private instructions are never read.

## Approval (governance contract)

Distribution follows `contracts/http/governance/v1/openapi.yaml`:

1. Read `GET {identity}/internal/v1/tenants/{tenant_id}/approval-requirements`.
2. If `agent.distribute` is required, call `POST {governance}/internal/v1/decisions` with
   `{tenant_id, agent_id, agent_version, action: "agent.distribute", scope, digest}`. The timeout
   is 2 s. Continue only on `allowed: true`.
3. Any error denies, but only for tenants with the rule. Other tenants never call governance.
   Decisions are not cached.

Scope `mcp` is used when a channel is configured or re-enabled, and for MCP discovery and
invocation. The channel type (`chatgpt`, `claude`, `copilot`, `mcp`) is the scope for external
connection tests and publication records.
`approval.decided.v1` rejections and revocations for `agent.distribute` disable live channels in
that scope: `mcp`/`general` disable all of them, a platform scope disables only that platform.

## Channels

Setup status moves `configured → locally_verified → externally_verified → published`, and only
on recorded evidence. See [docs/README.md](docs/README.md). External calls are off by default.
Distribution never publishes to a store; `published` is an administrator's attestation recorded
after an external verification.

## Run

```bash
uv sync
uv run agentos-distribution migrate
uv run agentos-distribution api      # 0.0.0.0:8000
```

In the stack: `make catalog`, add `- distribution/compose.yaml` to the root include locally,
then `make up PROFILES=distribution`.

| Variable | Default | Purpose |
| --- | --- | --- |
| `AGENTOS_REGISTRY_URL` / `_GOVERNANCE_URL` / `_RUNTIME_URL` | `http://<service>:8000` | Sibling internal APIs |
| `AGENTOS_DISTRIBUTION_EXTERNAL_CALLS` | `false` | Allow connection tests against public URLs |
| `AGENTOS_DISTRIBUTION_LOCAL_CREDENTIALS` | `true` outside production | Local test credentials |
| `AGENTOS_DISTRIBUTION_PUBLIC_MCP_URL` | `http://localhost:8080/mcp/v1` | URL shown to administrators |
| `AGENTOS_DISTRIBUTION_LOCAL_MCP_URL` | `http://127.0.0.1:8000/mcp/v1` | Target of local connection tests |
| `AGENTOS_DISTRIBUTION_ALLOWED_HOSTS` | `127.0.0.1:*,localhost:*,[::1]:*,distribution:*,api-gateway:*` | MCP DNS-rebinding allow-list; add public or tunnel hosts (`host:*` also admits the bare host) |
| `AGENTOS_DISTRIBUTION_EVENTS` | `true` | Consume `approval.decided.v1` |

The common variables (`AGENTOS_ENV`, database, NATS, identity, licensing, secrets) follow
`AGENTS.md`'s service runtime contract.

## Tests

```bash
uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest
```

Integration tests use real PostgreSQL 17 and NATS 2.11. They read `AGENTOS_TEST_DATABASE_URL`
and `AGENTOS_TEST_NATS_URL` when set. Otherwise they start `tests/compose.test.yaml` (project
`agentos-distribution-test`, host ports 55437 and 54227). Sibling services are fakes that serve
the contracts' HTTP shapes; registry and runtime payloads are validated against their OpenAPI
files when present, and the acceptance tests drive the official MCP SDK client over HTTP.
