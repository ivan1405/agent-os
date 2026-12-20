# Ingestion

Optional module (`kind: optional`, Compose profile and entitlement `ingestion`). It imports
local agent session logs from Claude Code, Codex and GitHub Copilot CLI, plus versioned normalized batches,
into metadata-only records, and publishes `session.imported.v1`, `usage.recorded.v1` and
`usage.attributed.v1`
through a transactional outbox. FinOps and Observability read usage through the
tenant-scoped export.

- HTTP contract: [`contracts/http/ingestion/v1/openapi.yaml`](../contracts/http/ingestion/v1/openapi.yaml)
- Events: [`session.imported`](../contracts/events/session.imported/v1/schema.json),
  [`usage.recorded`](../contracts/events/usage.recorded/v1/schema.json),
  [`usage.attributed`](../contracts/events/usage.attributed/v1/schema.json)
- Manifest: [`module.yaml`](module.yaml)

## Cloud agent inventory

Builders can add a personal connection in **Ingestion → Connect account**. The worker
refreshes roughly every six hours and retries failures, keeping the last successful
inventory. **Registry → My agents → Cloud agents** shows the reusable agent objects
visible to the credential; connecting does not imply provider-side ownership. The
inventory stores provider ID, name, description, model and modification time when
available. Instructions, arbitrary metadata, provider responses, and session data
are not stored. Register creates a private, metadata-only external agent and version
that can be shared through the usual Marketplace listing approval flow. It does not
copy agent execution or credentials.

### Connecting an account

| Provider | How users connect | Why |
| --- | --- | --- |
| Microsoft Copilot Studio | **Sign in with Microsoft**, then choose an environment | Entra [authorization code + PKCE](https://learn.microsoft.com/en-us/entra/identity-platform/v2-oauth2-auth-code-flow) with delegated Dataverse access; environments come from the [Global Discovery Service](https://learn.microsoft.com/en-us/power-apps/developer/data-platform/discovery-service) |
| GitHub Copilot | **Sign in with GitHub**, then choose your account or an organization and optionally one repository | GitHub [OAuth app web flow with PKCE](https://docs.github.com/en/apps/oauth-apps/building-oauth-apps/authorizing-oauth-apps) |
| OpenAI | One API key field with a link to [API keys](https://platform.openai.com/api-keys) | OpenAI documents no third-party OAuth for the Agents API |
| Claude | One API key field with a link to [API keys](https://platform.claude.com/keys/api-keys) | [Sign in with Claude](https://platform.claude.com/docs/en/manage-claude/authentication) grants identity scopes; Managed Agents require an API key |

When the administrator has not configured a provider's sign-in, its button is
disabled and explains that a one-time setup is needed. **Advanced** keeps the
technical form (service principal, GitHub token, connection name) for every
provider, and existing manual connections keep working unchanged.

Sign-in uses a server-generated `state` that is encrypted, expires after ten minutes
and is bound to the tenant and user, plus a PKCE `S256` verifier kept inside that state.
The redirect URI is derived from `AGENTOS_PUBLIC_URL` and must match the one
registered with the provider exactly. The frontend callback page posts the code to
the API and removes it from the address bar. Tokens are exchanged, refreshed and
stored (AES-GCM, bound to tenant and connection) only by the server, never returned
to the browser or logged. A signed-in connection does not sync until its
environment or organization is chosen; the name is filled from the account and then
the chosen scope. When the provider revokes the grant, the connection shows
"sign-in expired" and the user signs in again.

### Administrator setup for provider sign-in

Set the public origin users open in their browser and register one app per provider
with redirect URI `<AGENTOS_PUBLIC_URL>/ingestion/connections/callback`, for example
`https://agentos.example.com/ingestion/connections/callback` (local:
`http://localhost:8080/ingestion/connections/callback`). Put the values in `.env`
(see `.env.example`) or point the `*_FILE` variables at secret files, then restart
the ingestion services. Never commit them.

| Variable | Value |
| --- | --- |
| `AGENTOS_PUBLIC_URL` | `https://` origin without a path (`http://` only for localhost) |
| `AGENTOS_INGESTION_MICROSOFT_CLIENT_ID` / `_CLIENT_SECRET` (or `_CLIENT_SECRET_FILE`) | Entra application (client) ID and client secret |
| `AGENTOS_INGESTION_GITHUB_CLIENT_ID` / `_CLIENT_SECRET` (or `_CLIENT_SECRET_FILE`) | GitHub OAuth app client ID and client secret |

**Microsoft (Copilot Studio)**

1. Microsoft Entra admin center → App registrations → New registration. Supported
   account types: *Accounts in any organizational directory (multitenant)*.
2. Add a **Web** platform redirect URI (above).
3. API permissions → Add → *Dynamics CRM* → Delegated → `user_impersonation`.
   `openid`, `profile` and `offline_access` are requested at sign-in.
4. Certificates & secrets → New client secret; copy the value into the secret setting.
5. If a customer tenant blocks user consent, its administrator grants consent once.
   Each user needs a Dataverse security role that can read Agent and Agent
   Component records in the environment they pick.

**GitHub**

1. GitHub → Settings → Developer settings → OAuth Apps → New OAuth App (under the
   organization that should own it).
2. Authorization callback URL: the redirect URI above. Device flow is not needed.
3. Generate a client secret and copy the client ID and secret into the settings.
4. Sign-in requests `read:org` and `repo` (GitHub's only scope that reads private
   repository contents). Organizations that restrict third-party OAuth apps must
   approve the app before their organization appears.

Provider APIs checked in December 2026:

- **OpenAI API**: use a project API key for [List agents](https://developers.openai.com/api/reference/resources/beta/subresources/agents/methods/list),
  `GET /v1/agents` with `OpenAI-Beta: agents=v1`. This lists reusable API agents, not
  personal ChatGPT GPTs or Workspace Agents. The Workspace Agents public API
  [triggers known agents](https://developers.openai.com/workspace-agents); it is not
  an inventory API. [Assistants](https://developers.openai.com/api/docs/assistants/migration)
  and [Agent Builder](https://developers.openai.com/api/docs/guides/agent-builder)
  are shut down, and [legacy ChatGPT GPTs are retiring](https://help.openai.com/en/articles/8555535-managing-gpt-access-in-enterprise-and-edu-workspaces).
  ChatGPT Enterprise/Edu compliance exports are a separate admin integration and
  are not used here. The API agent list does not expose a dedicated description field.
- **Anthropic**: use an API key for the Claude workspace with
  [Managed Agents](https://platform.claude.com/docs/en/api/beta/agents/list),
  `GET /v1/agents` with `anthropic-beta: managed-agents-2026-04-01`. This is
  not a list of [Claude.ai Projects](https://platform.claude.com/docs/en/api/compliance/apps/projects/list),
  [Skills](https://platform.claude.com/docs/en/api/beta/skills/list), or Claude Code
  sessions. Projects group work, and skills are components, not standalone agents.
- **Microsoft Copilot Studio**: use an [Entra service principal](https://learn.microsoft.com/en-us/power-apps/developer/data-platform/use-single-tenant-server-server-authentication)
  configured as a Dataverse application user with read access to Agent records.
  Enter the environment HTTPS origin, Entra tenant ID, application ID and client
  secret. Ingestion reads [Dataverse bots](https://learn.microsoft.com/en-us/power-apps/developer/data-platform/webapi/reference/bot?view=dataverse-latest)
  (`GET /api/data/v9.2/bots`) for ID, name and modified time, expanding the Custom
  GPT component for its [description only](https://learn.microsoft.com/en-us/microsoft-copilot-studio/guidance/kit-agent-inventory-data-source).
  Grant read access to Agent Component records too. The inventory does not fetch
  model configuration from component content.
- **GitHub Copilot**: enter `owner/repository` for repository agents or an
  organization slug for organization agents in `.github` and `.github-private`.
  Use a token with read access to the relevant repositories' Contents. Ingestion
  reads [GitHub Contents](https://docs.github.com/en/rest/repos/contents#get-repository-content)
  at `.github/agents` (repository) or `agents` (organization); it reads only
  name, description and model from profile frontmatter, discards the body, and
  gets the modification time from the latest file commit. For
  `enterprise:<slug>`, the [enterprise custom agent list](https://docs.github.com/en/enterprise-cloud@latest/rest/copilot/copilot-custom-agents#get-custom-agents-for-an-enterprise)
  additionally requires Enterprise AI controls read access (or classic
  `admin:enterprise`), plus repository Contents read access.

Previous usage-only connections no longer appear as agents or generate reports.
Reconnect with inventory permissions if your existing credential cannot list agents.
Credentials are encrypted using the mounted `service_secret` and never returned.
If the service secret is rotated, reconnect the affected accounts. Disconnecting
deletes the stored inventory and credential, not the provider key or registered agent.

## Processes

| Command | Compose service | Role |
| --- | --- | --- |
| `agentos-ingestion migrate` | `ingestion-migrate` | Alembic upgrade, one shot |
| `agentos-ingestion api` | `ingestion` | FastAPI on `0.0.0.0:8000`, `/health/live`, `/health/ready` (database) |
| `agentos-ingestion worker` | `ingestion-worker` | Queues due polls, runs queued imports in order, relays the outbox to JetStream |

## Sources and safety

- **Samples are opt-in:** two built-in roots, `fixtures-claude-code` and `fixtures-codex`,
  hold the original synthetic files under [`fixtures/`](fixtures). They are hidden unless
  `AGENTOS_SAMPLE_DATA=on` (the test stacks); `AGENTOS_INGESTION_FIXTURES` overrides that
  with `on`, `off` or `auto` (only while no real root is configured). Every tenant may bind them; their usage is flagged
  `simulated: true`, and `GET /api/v1/ingestion/tools` flags each source with `simulated`.
- **Real data:** the operator mounts a tool's folder read-only and names the
  tenants it belongs to. `make up` adds the overlays in [`sources/`](sources/)
  (`claude-code.yaml`, `codex.yaml`, `copilot.yaml`) when `AGENTOS_CLAUDE_PROJECTS`, `AGENTOS_CODEX_SESSIONS` or `AGENTOS_COPILOT_SESSIONS`
  are set; they set `AGENTOS_INGESTION_CLAUDE_CODE_ROOT`, `AGENTOS_INGESTION_CODEX_ROOT` or
  `AGENTOS_INGESTION_COPILOT_ROOT` and `AGENTOS_INGESTION_SOURCE_TENANTS`
  (`AGENTOS_SOURCE_TENANT`, default your Local development tenant). Other layouts can be listed in
  `AGENTOS_INGESTION_ROOTS` (JSON: `name`, `kind`, absolute container `path`, optional
  `tenants` allow-list). Raw paths never appear in the API.
- **Sources for approved roots:** when the worker starts, every tenant a real root is
  approved for gets an enabled source named after the root, polled every
  `AGENTOS_INGESTION_SOURCE_POLL_SECONDS` (60), unless the tenant already has a source on
  that root. Its first import is queued at once. Users can add more sources, but only on
  roots approved for their tenant.
- A root may not be `/`, a system directory, the home directory or an ancestor of it.
  Symlinks are followed only when the target stays inside the root; files are opened with
  `O_NOFOLLOW` and their inode is checked again after opening.
- Limits (environment): `AGENTOS_INGESTION_MAX_FILE_BYTES` (256 MiB, larger files are
  skipped with `file_too_large`), `AGENTOS_INGESTION_MAX_RECORD_BYTES` (8 MiB, larger
  lines are quarantined as `record_too_large`), `AGENTOS_INGESTION_MAX_FILES` (10 000 per
  source), `AGENTOS_INGESTION_MAX_DEPTH` (6). Normalized batches are limited to 8 MiB.

## Behavior specification

This is an independent specification. AgentsView was used only as a behavioral reference
(its public documentation, in particular
[`docs/internal/session-format-sources.md`](https://github.com/kenn-io/agentsview/blob/main/docs/internal/session-format-sources.md),
and the README at <https://github.com/kenn-io/agentsview>). No AgentsView source, tests,
schemas or sample data were copied, translated or ported; the fixtures here are original.

### Connector interface

Each tool adapter implements `discover(root)`, `read(handle, offset, line_no, stop)`,
`normalize(row, state, context)` and `checkpoint(state)`
([`application/ports.py`](src/agentos_ingestion/application/ports.py)). Adapters return
metadata only: session ids, record ids, roles, timestamps, model, tool names and token
counts. They never return message text, tool arguments or tool output.

### Claude Code (`kind: claude_code`)

- Files: `*.jsonl` below the root (Claude Code keeps one file per session under
  `projects/<encoded project directory>/`). The first directory below the root is the
  project; it is stored only as a keyed hash with a redacted label.
- Rows with `type` `user` or `assistant` become records; `message.content` blocks of type
  `tool_use` / `tool_result` set the role `tool_call` / `tool_result` and keep only the
  tool name. Other types (`summary`, `system`, `file-history-snapshot`, unknown ones) are
  skipped.
- Usage comes from `message.usage` on assistant rows: `input_tokens` is uncached input,
  `cache_read_input_tokens` cache read, `cache_creation_input_tokens` cache write,
  `output_tokens` output. The usage id is the API message id (`message.id`), so the
  several rows Claude Code writes while one response streams collapse into one usage
  record that keeps the largest output count (`reconciliation: max_snapshot`). Rows with
  model `<synthetic>` (local error replies) are records but not usage.

### Codex (`kind: codex`)

- Files: `rollout-*.jsonl` below the root (Codex keeps `sessions/YYYY/MM/DD/` and
  `archived_sessions/`). The session id comes from `session_meta.payload.id`, else from
  the file name.
- `session_meta` sets session, provider and project (from `cwd`, hashed); `turn_context`
  sets the current model. `response_item` `message`, `function_call`,
  `custom_tool_call`, `local_shell_call` and their outputs become records. `reasoning`,
  `compacted` and other event messages are skipped.
- `event_msg` `token_count` carries `info.total_token_usage` (cumulative) and usually
  `info.last_token_usage` (this call). The call's usage is `last_token_usage`; without it
  the delta between consecutive totals is used (`cumulative_delta`), and a total smaller
  than the previous one starts a new baseline (`cumulative_reset`). A repeated identical
  total (Codex re-emits it) is a duplicate: the usage id hashes the complete cumulative
  object. `input_tokens` includes cached input, so uncached input is
  `input_tokens - cached_input_tokens`. A row that reports `cached_input_tokens` but no
  cache-write counter has cache write 0; a row without cache counters leaves cache read,
  cache write and uncached input `null`. `reasoning_output_tokens` is reasoning.

### GitHub Copilot CLI (`kind: copilot`)

- Files: the root is `~/.copilot/session-state`; each session is `<session>.jsonl` (older
  CLI versions) or `<session>/events.jsonl`. Other files there are ignored.
- Rows are `{type, data, timestamp, id}`. `session.start` gives the session id and working
  directory (hashed into the project), `session.model_change` the model. `user.message`,
  `assistant.message` (plus one tool-call record per `toolRequests` entry, name only) and
  `tool.execution_complete` become records; messages from skills are skipped.
- Usage: each `session.usage_record` receipt is one call (`data.usage`: `inputTokens`
  includes `cacheReadTokens` and `cacheWriteTokens`; `outputTokens`, `reasoningTokens`).
  Sessions without receipts report per-model totals in `session.shutdown.modelMetrics`;
  those count until the first receipt and are skipped after it, because later shutdown
  totals repeat what the receipts recorded. Provider is `github-copilot`; Claude model
  names have dots replaced by dashes (`claude-sonnet-4.5` -> `claude-sonnet-4-5`).

### Tokens and money

- Categories: `input_uncached`, `cache_read`, `cache_write`, `output`, optional
  `reasoning`. A counter the tool did not report stays `null` (missing is not zero) and
  is listed in `missing_categories`. Every usage is published as `usage.recorded.v1`
  (1.1) and exported with the same `tokens` and `missing_categories`; `confirmed` is
  true when the four required categories are known.
- Imported usage is unpriced: `pricing.status: unpriced`, `estimated_cost: null`.
  FinOps prices it. Money, when present, is a decimal string.

### Identity, checkpoints and duplicates

- Record ids hash `(tool kind, session, tool record id)`; usage ids hash
  `(tenant, tool kind, scope, invocation)`. Both are tenant-scoped and stable across
  reimports, overlapping files, rotated copies and restarts, so the same call is never
  counted twice.
- Each file has a checkpoint: source, root-relative path, generation, byte offset, line
  number, size, mtime, inode, device, a digest of the first 4 KiB and the parser state
  (Codex cumulative baseline). A run reads only complete lines after the offset.
- A partial final line is left unread and reported as `pending_bytes`; the next run reads
  it once it ends with a newline.
- A new inode or a changed head digest is a rotation; a file shorter than its checkpoint
  is a truncation. Both start a new generation at offset 0; stable ids turn rows already
  imported into duplicates.
- Records, usage, quarantine rows, the checkpoint and the outbox events of each chunk
  (1 000 lines) are written in one transaction, so a crash resumes at the last committed
  line with nothing lost or doubled.
- Usage stays open while a streaming response can still grow: the last usage of a file is
  settled once the file has not changed for `AGENTOS_INGESTION_SETTLE_SECONDS` (30 s).
  Settling assigns the per-tenant export `sequence` and publishes `usage.recorded.v1`.

### Malformed rows

Invalid JSON, non-object rows, invalid encodings, oversized rows, unparsable timestamps
and invalid counters are quarantined with a code, a fixed explanation, the line number,
byte offset, size and a 16-hex SHA-256 prefix of the row; the row itself is never stored.
The import continues with the next row. Unknown record types and unknown fields are
skipped (schema drift does not fail an import).

### Sources, runs and mapping

- Import modes: `incremental`, `rescan` (re-reads from offset 0; everything known counts as
  duplicate), `retry`, and `poll` (queued by the worker when `poll_interval_seconds`
  elapsed). One queued or running run per source.
- Source status: state, last sync, totals of accepted / duplicate / skipped / failed rows,
  tracked files, pending bytes, quarantined rows and an actionable error with a suggested
  action. Run counts are per row; `usage_recorded` counts new unique usage records.
- Owners map a project or a whole source to a registry agent id. Imported sessions stay
  distinct from native registry agents; unmapped sessions and usage remain visible to
  every role allowed to read them (`mapped=false` filter).
- A mapping change also moves usage that was already published: ingestion updates its own
  usage rows and publishes `usage.attributed.v1` (tool, session ids, new agent or `null`),
  and FinOps and Observability move their stored records. Usage published later carries
  the new agent. Project mappings still win over source mappings.
- `GET /api/v1/ingestion/tools` lists each coding tool with sources or sessions in the
  tenant: session, mapped-session and project counts, first and last activity, models,
  token sums and its sources' mappings. The Registry's "Discovered" list uses it; cost
  comes from FinOps (`source` and `session` breakdowns). Sessions carry their token sums.

### Usage export

`GET /api/v1/ingestion/usage` (users) and `GET /internal/v1/tenants/{tenant_id}/usage`
(service tokens of `finops` and `observability`; the tenant's licence is re-checked) page
through usage by `sequence`. The first page fixes a snapshot `boundary`; cursors are
HMAC-signed, bound to tenant, listing and filters, and keep the boundary, so pages are
stable while imports continue. `since_boundary` returns only usage settled after an
earlier boundary, for incremental backfill. `occurred_from` / `occurred_to` filter
history.

## Privacy

Stored and emitted data is metadata only. Prompts, model outputs, tool arguments, tool
output, secrets and raw file paths never reach the database (apart from root-relative
file names in checkpoints), events, API responses or logs. Integration tests plant
sentinel strings in every content field and fail if any appears.

## Development

```bash
uv sync
uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest
```

Integration tests use real PostgreSQL 17 and NATS 2.11: set `AGENTOS_TEST_DATABASE_URL`
(a role that may create databases) or let them start throwaway `postgres:17-alpine` and
`nats:2.11-alpine` containers on random loopback ports.

In the stack: `make catalog`, add `- ingestion/compose.yaml` to the root `include`
locally, then `make up PROFILES=ingestion`.

## Known gaps

- Claude Code subagent files and Codex `archived_sessions` are discovered like any other
  matching file; there is no separate subagent relationship yet.
- `usage.recorded.v1` is published only for usage with all four categories; partial usage
  is exported but not evented.
- Imported usage is not priced here.
- GitHub sign-in uses an OAuth app, whose `repo` scope also grants write access;
  ingestion only reads. A GitHub App would allow read-only repository permissions.
- Repository selection after GitHub sign-in is a typed name, not a list.
- Enterprise custom agents (`enterprise:<slug>`) still need the Advanced form.
- Microsoft sign-in uses the commercial cloud endpoints only (no GCC/sovereign clouds).

## Contract requests (lead-owned paths)

- Open: include `ingestion/compose.yaml` in the root `compose.yaml` and regenerate
  `contracts/modules/catalog.json` (the lead does both at merge).
- Open: list `identity` and `licensing` in `module.yaml` `dependencies.required` once their
  manifests are on `integration`.
- Declined for now: a `tenant_id` column on the shared outbox; tenancy stays in the
  envelope.
- Done: `make up` adds the `sources/` overlays for the folders set in `.env`;
  `usage.recorded.v1` 1.1 allows null categories and `missing_categories`.
