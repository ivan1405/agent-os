# Agent OS

Agent OS is a governance platform for AI agents. It shows who owns each
agent, which versions and tools it uses, what it costs, how it scores in
evaluations and where it is published. It also helps you build agents and
distribute them to ChatGPT, Claude, Microsoft 365 Copilot and any MCP client.

It runs locally with Docker Compose as independently deployable Python
services (FastAPI, `uv`), PostgreSQL, NATS JetStream and a React frontend.

> Status: early development on the `integration` branch. See
> [`docs/implementation-tracker.md`](docs/implementation-tracker.md).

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
