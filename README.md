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

Open http://127.0.0.1:8080 and sign in with your git email (`git config user.email`)
and the password `agentos-dev`: in development, `make up` creates that account as an
admin of your own tenant, Local, which your sessions are imported into unless
`AGENTOS_SOURCE_TENANT` names another (set `AGENTOS_DEV_USER_EMAIL` and
`AGENTOS_DEV_USER_NAME` in `.env` to use others).

The stack holds only your own data. `AGENTOS_SAMPLE_DATA=on` in `.env` adds the
synthetic data the test suites use: the accounts in
[`contracts/auth/dev-accounts.json`](contracts/auth/dev-accounts.json), such as
`ada@northwind.example` (Northwind admin, same password), sample sessions, and
Studio's simulated `local` provider and `catalog.search` tool. Without it, Studio
offers the live providers only (see [`model-gateway`](model-gateway/README.md) for
their keys). Run `make reset` once to drop synthetic data a stack seeded earlier.

With `AGENTOS_ENV=development` (the `.env.example` default), licensing grants
every module to the development tenants at startup. It only adds missing
grants, so a licence you suspend or revoke stays that way. Set
`AGENTOS_DEV_LICENSES=none` in `.env` to start unlicensed and grant modules
yourself under **Modules & licenses**, signed in as the synthetic platform operator
`operator@agentos.example` (needs `AGENTOS_SAMPLE_DATA=on`). `make down` stops the
stack;
`make reset` also deletes its data and generated secrets.

### Your Claude Code, Codex and Copilot CLI sessions

Like agentsview, `make up` finds the session folders of the coding tools you use
and connects the ones that exist, read-only:

| Tool | Folder |
|---|---|
| Claude Code | `~/.claude/projects` |
| Codex | `~/.codex/sessions` |
| Copilot CLI | `~/.copilot/session-state` |

Nothing else in your home directory is mounted. Each folder becomes a source of
your Local tenant (set `AGENTOS_SOURCE_TENANT` for another tenant) that imports at
once and then every minute.

Progress is under **Ingestion**; each tool is listed under **Registry →
Discovered on this machine**, and sessions and tokens appear under **Sessions**
and **Usage & cost**. Cost is estimated at public API list prices bundled with
FinOps for Claude, GPT/Codex and Gemini models; Copilot CLI usage is priced at
the API price of the model it ran, since Copilot bills by subscription. To use
your own rates for a model, add a price version (**Budgets → Price versions**);
models in neither stay unpriced.

To use another folder, set its absolute path in `.env` (`AGENTOS_CLAUDE_PROJECTS`,
`AGENTOS_CODEX_SESSIONS`, `AGENTOS_COPILOT_SESSIONS`); set
`AGENTOS_LOCAL_SESSIONS=off` to connect none. Plain `docker compose up` does not
look for these folders; use `make up`.

## Repository map

| Path | What it is |
| --- | --- |
| `contracts/` | Module manifest schema, HTTP and event contracts, auth and licensing contracts |
| `packages/` | Shared technical Python packages: `service-kit`, `auth`, `messaging` |
| `infrastructure/` | PostgreSQL, NATS, provisioning, Compose wiring and scripts |
| `identity/`, `licensing/`, `api-gateway/` | Core: sign-in, tenants, roles, module licences, the single public entry point |
| `registry/`, `marketplace/` | Agent catalog, ownership, versions, discovery and access grants |
| `studio/`, `runtime/`, `model-gateway/` | Build agents, run pinned versions, call model providers with metering |
| `ingestion/` | Import local Claude Code, Codex and Copilot CLI sessions |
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
