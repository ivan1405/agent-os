# Agent OS system tests

Repository-level tests that treat the modules as black boxes: they read contracts, boot
Compose stacks and talk HTTP, NATS and PostgreSQL. This is its own uv project
(Python 3.13) and imports no module package.

```sh
cd tests
uv sync --frozen
uv run playwright install chromium   # only for e2e
uv run ruff format --check . && uv run ruff check . && uv run mypy src && uv run pytest
```

## Suites

| Entry point | Suite | Needs |
| --- | --- | --- |
| `uv run agentos-tests-contracts` | `contracts/`: every `module.yaml` against the schema and brief rules, Compose consistency, event examples against schema + envelope, OpenAPI parse/lint/compatibility, live FastAPI schema vs reviewed contract, no cross-module imports, required project files, catalog | Docker for the Compose model; a running project (`AGENTOS_TEST_PROJECT`) for live schemas |
| `uv run agentos-tests-integration` | `integration/`: the five brief workflows and licensing rules through the gateway | Docker Compose 2.30+, the modules |
| `uv run agentos-tests-resilience` | `resilience/`: stopped consumer catch-up, broker outage + outbox, duplicate delivery, crash between commit and ack, on real NATS and PostgreSQL | Docker |
| `uv run agentos-tests-deployment` | `deployment/`: `docker compose config`, boot Core / each profile / all profiles, progressive release (a profile added to a running stack creates only its containers; its worker connects to NATS), single-service restart, cross-database denial | Docker Compose 2.30+ |
| `uv run agentos-tests-e2e` | `e2e/`: Playwright accessibility and layout checks; journeys once `frontend/` lands | Chromium; `AGENTOS_TEST_UI_URL` for the app |

Each entry point forwards extra arguments to pytest, for example
`uv run agentos-tests-deployment -k progressive -x`. `uv run pytest` runs all suites.

## Skips

A test that needs a module, contract, Compose include, frontend or Docker that is not on the
branch yet skips with the missing piece and its workstream, for example
`needs finops (workstream D): finops/module.yaml is not on this branch yet`. Markers:
`requires_modules`, `requires_contracts`, `requires_frontend`, `requires_stack`. As modules merge
into `integration`, the same tests run for real; nothing needs to be enabled by hand.

## Stacks

Every stack gets its own Compose project (`agentos-test-<suite>-<random>`) and free loopback
ports, so suites can run beside a developer's `make up` stack (project `agentos`). Stacks are
removed with their volumes after the test unless `AGENTOS_TEST_KEEP_STACK=1`.

| Variable | Use |
| --- | --- |
| `AGENTOS_TEST_COMPOSE_FILES` | Compose files to use (`:`-separated); default `compose.yaml` plus `compose.test.yaml` when present |
| `AGENTOS_TEST_HTTP_PORT` | Host port for the gateway (default: a free loopback port) |
| `AGENTOS_TEST_GATEWAY_URL` | Run integration journeys against an existing stack instead of booting one; tests that stop containers then skip |
| `AGENTOS_TEST_PROJECT` | Compose project whose running services the live-schema contract tests inspect |
| `AGENTOS_TEST_KEEP_STACK` | Keep integration/deployment stacks for debugging |
| `AGENTOS_TEST_DATABASE_URL` | PostgreSQL admin URL for resilience tests (default: a throwaway `postgres:17-alpine` container) |
| `AGENTOS_TEST_NATS_IMAGE`, `AGENTOS_TEST_POSTGRES_IMAGE` | Override container images |
| `AGENTOS_TEST_BASE_REF` | Git ref for compatibility checks (default `origin/integration`) |
| `AGENTOS_TEST_UI_URL` | Frontend URL for e2e journeys |
| `AGENTOS_TEST_MCP_PATH` | MCP endpoint path on the gateway (default `/mcp/v1`) |

## Data

Synthetic only: the development accounts in `contracts/auth/dev-accounts.json`, generated agent
names, `*.example` / `*.invalid` hosts and synthetic token counts and prices (USD 2 and USD 8 per
million input and output tokens, so 1,000 + 250 tokens cost exactly `0.004`). Never point these
tests at real sessions, credentials or providers. Their stacks run with `AGENTOS_SAMPLE_DATA=on`,
which seeds those accounts and offers Studio's simulated `local` provider; `make up` has none of it.

## Writing tests

Assert observable behaviour with literal expected values. Integration journeys call operations by
`operationId` from `contracts/http/<module>/v1/openapi.yaml` (`agentos_tests.gateway`), so a
contract change that breaks a journey fails with the operation name. Operations of modules whose
contracts are not on `integration` yet are named in `src/agentos_tests/journeys.py`; align them
with the reviewed contract when it merges.
