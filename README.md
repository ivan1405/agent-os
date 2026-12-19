# Agent OS

Agent OS is a governance platform for AI agents. It shows who owns each
agent, which versions and tools it uses, what it costs, how it scores in
evaluations and where it is published. It also helps you build agents and
distribute them to ChatGPT, Claude, Microsoft 365 Copilot and any MCP client.

It runs locally with Docker Compose as independently deployable Python
services (FastAPI, `uv`), PostgreSQL, NATS JetStream and a React frontend.

> Status: first iteration. Progress and known gaps are in
> [`docs/implementation-tracker.md`](docs/implementation-tracker.md).

## Run locally

You need Docker with Compose 2.30 or later.

```bash
make up PROFILES="*"   # creates .env from .env.example, then builds and starts every module
```

Open http://127.0.0.1:8080 and sign in as `ada@northwind.example` (Northwind
admin) or `operator@agentos.example` (platform operator). Every development
account in [`contracts/auth/dev-accounts.json`](contracts/auth/dev-accounts.json)
uses the password `agentos-dev`.

With `AGENTOS_ENV=development` (the `.env.example` default), licensing grants
every module to the development tenants at startup. It only adds missing
grants, so a licence you suspend or revoke stays that way. Set
`AGENTOS_DEV_LICENSES=none` in `.env` to start unlicensed and grant modules
yourself under **Modules & licenses**. `make down` stops the stack;
`make reset` also deletes its data and generated secrets.

### Import your real Claude Code, Codex and Copilot CLI sessions

The stack shows synthetic sample sessions until you point it at your own folders.
Add the ones you use to `.env` as absolute paths (`~` is not expanded), then run
`make up PROFILES="*"` again:

```dotenv
AGENTOS_CLAUDE_PROJECTS=/Users/you/.claude/projects
AGENTOS_CODEX_SESSIONS=/Users/you/.codex/sessions
AGENTOS_COPILOT_SESSIONS=/Users/you/.copilot/session-state
```

Each folder is mounted read-only, and nothing else in your home directory is.
It becomes a source of Northwind Labs (set `AGENTOS_SOURCE_TENANT` for another
tenant) that imports at once and then every minute. Progress is under
**Ingestion**; sessions and tokens appear under **Sessions** and **Usage & cost**.
Cost needs a price version for each model (**Budgets → Price versions**);
without one, usage is listed as unpriced.

## Repository map

| Path | What it is |
| --- | --- |
| `contracts/` | Module manifest schema, HTTP and event contracts, auth and licensing contracts |
| `packages/` | Shared technical Python packages: `service-kit`, `auth`, `messaging` |
| `infrastructure/` | PostgreSQL, NATS, provisioning, Compose wiring and scripts |
| `identity/`, `licensing/`, `api-gateway/` | Core: sign-in, tenants, roles, module licences, the single public entry point |
| `registry/`, `marketplace/` | Agent catalog, ownership, versions, discovery and access grants |
| `studio/`, `runtime/`, `model-gateway/` | Build agents, run pinned versions, call model providers with metering |
| `ingestion/` | Import local Claude Code and Codex sessions (synthetic fixtures by default) |
| `observability/`, `finops/` | Runs, traces, usage, rates, costs and budgets |
| `evaluations/`, `governance/` | Evaluation suites, approval rules and policy enforcement |
| `distribution/` | Channels: local MCP endpoint and setup guides for ChatGPT, Claude and Copilot |
| `frontend/` | React application |
| `tests/` | Cross-service, resilience, browser and deployment tests |

Conventions for contributors and agents are in [`AGENTS.md`](AGENTS.md).

## Developing a shared package

```bash
cd packages/auth
uv run ruff format --check . && uv run ruff check . && uv run mypy src tests && uv run pytest
```

Messaging integration tests need Docker (they start a throwaway NATS) and a
PostgreSQL URL:

```bash
cd packages/messaging
AGENTOS_TEST_DATABASE_URL=postgresql+psycopg://postgres:test@127.0.0.1:5432/postgres uv run pytest
```

Validate module manifests with `uv run infrastructure/scripts/catalog.py --check`.
