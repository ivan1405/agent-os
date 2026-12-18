# Build Agent OS in this repository

Act as the lead engineer and integration owner. Implement a working, locally runnable product. Use parallel Devin sessions for independent work where available. Inspect the repository, establish contracts, write code, integrate it, run it, and verify it in a browser. Continue through the milestones without waiting for approval of routine design decisions. Preserve existing work and follow repository instructions. Keep work on feature branches. Leave production deployments, public publication, real purchases, and merging to the default branch to the owner.

## 1. Product outcome

Agent OS lets an organization discover the agents it already has, build and host new agents, offer approved versions through a private marketplace, and govern usage, quality and cost across channels. The first user should be able to do all of the following from the React UI on a laptop with Docker Compose and no paid credentials.

1. Register an existing external agent, assign an owner and make it discoverable to authorized colleagues.
2. Create a native agent in Studio, save a draft, publish an immutable version, list it, find it in the marketplace and run it in a playground. See which version actually ran.
3. Import synthetic Claude Code and Codex sessions. Inspect the normalized sessions, model usage and cost breakdown alongside native executions.
4. Enable FinOps for just one tenant after usage has already arrived. Backfill eligible history once. Confirm the second tenant stays locked out. Revoke the license without redeploying anything.
5. Evaluate a version, enforce an approval rule and expose an approved version through a working local MCP endpoint. Show how to connect ChatGPT, Claude and Microsoft 365 Copilot.

The strongest demo is adding a service to a running installation and granting a license without changing any producer, rebuilding the frontend or restarting unrelated services. Design and test for that outcome.

## 2. Organize parallel work

Start by inspecting the current branch, working tree, existing code, CI and Docker capabilities. If the repository is empty, initialize the structure below. Record assumptions and decisions in a short implementation plan. Start implementing immediately.

Before splitting work, commit a small shared baseline on an integration branch. Include the module manifest format, HTTP and event schemas with example payloads, auth and entitlement contracts, one runnable service example, frontend feature interface, test fixtures and Compose conventions. Pin the baseline commit. Give each workstream the same commit and this brief. Use schema-derived mocks or fakes while siblings are in progress. Replace them with actual integration tests before sign-off.

Spawn independent Devin child sessions or parallel tasks where supported and within the workspace's configured limits. Use one branch and isolated checkout per workstream. Use unique Compose project names and configurable host ports for concurrent integration tests. Run as many ready workstreams concurrently as capacity allows. If session orchestration is unavailable, keep the same boundaries and execute them in dependency order yourself. Do not stop at a list of tasks or claim sessions were launched without evidence.

| Owner | Exclusive paths and outputs |
|---|---|
| Lead | Root files, infrastructure/, packages/, contracts/, CI, shared documentation, final integration and review |
| A | identity/, licensing/, api-gateway/ and their contract tests |
| B | registry/, marketplace/ and catalog lifecycle tests |
| C | ingestion/, original synthetic fixtures, connector tests and ingestion notes |
| D | observability/, finops/ and reconciliation tests |
| E | studio/, runtime/, model-gateway/ and run lifecycle tests |
| F | distribution/, local MCP client smoke test and channel setup guides |
| G | evaluations/, governance/ and policy enforcement tests |
| H | frontend/ including design system, all feature pages, API clients and component tests |
| I | tests/ for cross-service, resilience, browser and deployment verification |

Give each session a focused brief with its paths, dependencies, required contracts, acceptance cases and return format. Each owner supplies service-local migrations, tests, README, module manifest and Compose fragment as applicable. Only the lead edits shared contracts, global lockfiles, root configuration and central wiring. Resolve contract gaps through the lead promptly. Keep a simple progress table with owner, branch, commit, dependencies, test evidence and blockers. Children must report changed files, commands, results and gaps. Review and integrate small commits continuously. Never overwrite another session's changes. Close sessions once their work is integrated.

## 3. Flat monorepo and service boundaries

### 3.1 Repository layout

Use one top-level directory per deployable project. The root name below represents the existing checkout. Do not nest a second repository inside it. Keep the flat layout, with no apps/ or services/ wrapper. The lead owns the root wiring. Each service owner controls its implementation and build inputs.

```text
agent-os/
├── frontend/             # React application
├── api-gateway/          # Core HTTP entry point and capability discovery
├── identity/             # Core users, tenants, memberships and roles
├── licensing/            # Core grants, plans, limits and audit
├── registry/             # Core agent records and published versions
├── marketplace/          # Discovery, listings and withdrawal
├── studio/               # Authoring, drafts and publishing
├── runtime/              # Hosted execution, runs and native usage
├── model-gateway/        # Live inference provider adapters
├── distribution/         # MCP server and channel configuration
├── ingestion/            # External usage sources and checkpoints
├── observability/        # Session, run and performance projections
├── finops/               # Pricing, costs and budget alerts
├── evaluations/          # Cases, checks and version comparisons
├── governance/           # Policies, review and approval decisions
├── contracts/            # Versioned interface definitions
├── packages/             # Shared technical libraries
├── infrastructure/       # Shared local infrastructure
├── tests/                # Cross-service verification
├── docs/                 # Architecture, operations and delivery tracker
├── .github/workflows/    # For repositories using GitHub Actions
├── compose.yaml          # Product entry point
├── compose.test.yaml     # Explicit test overlay
├── compose.sources.yaml  # Explicit read-only import mounts
├── .env.example
├── .gitignore
├── .dockerignore
├── Makefile
├── README.md
└── AGENTS.md
```

### 3.2 Backend project layout

Use ingestion as the reference for a stateful Python project. Substitute the service's own domain and package name throughout. Directory, Docker image and service IDs use kebab-case. Python imports use snake_case, e.g. model-gateway/src/model_gateway/. Keep only directories with a real implementation. Omit migrations and persistence for stateless services, and workers for services without background tasks.

```text
ingestion/
├── src/ingestion/
│   ├── __init__.py
│   ├── main.py                   # FastAPI app factory and dependency wiring
│   ├── config.py                 # Typed environment settings
│   ├── api/
│   │   ├── health.py
│   │   └── v1/
│   │       ├── sources.py
│   │       ├── imports.py
│   │       ├── usage.py          # Authorized historical export
│   │       └── schemas.py
│   ├── domain/
│   │   ├── usage.py
│   │   └── checkpoints.py
│   ├── application/
│   │   ├── ports.py              # Connector and persistence interfaces
│   │   ├── ingest.py
│   │   └── export_usage.py
│   ├── connectors/
│   │   ├── claude_code/
│   │   ├── codex/
│   │   └── normalized_batch/
│   ├── infrastructure/
│   │   ├── persistence/          # SQLAlchemy models and repositories
│   │   └── messaging/            # Outbox and event mapping
│   └── workers/
│       ├── poll_sources.py
│       └── publish_outbox.py
├── migrations/
│   ├── env.py
│   └── versions/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── contract/
│   └── fixtures/                 # Original synthetic records
├── alembic.ini
├── pyproject.toml
├── uv.lock
├── Dockerfile
├── compose.yaml
├── module.yaml
├── .env.example
└── README.md
```

Keep business rules in domain/ and orchestration in application/. HTTP routes and workers invoke the same use cases. Keep SQLAlchemy, NATS and provider SDKs in adapters. Wire dependencies at process startup. API, worker and migration commands can use the same immutable service image with distinct entry points. Give each process its own health or completion check.

### 3.3 React project layout

```text
frontend/
├── src/
│   ├── main.tsx
│   ├── app/
│   │   ├── router.tsx
│   │   ├── providers.tsx
│   │   ├── moduleRegistry.ts     # Lazy imports and capability mappings
│   │   └── shell/                # Navigation, search and tenant switcher
│   ├── features/
│   │   ├── identity/
│   │   ├── licensing/
│   │   ├── registry/
│   │   ├── marketplace/
│   │   ├── studio/
│   │   ├── runtime/
│   │   ├── model-gateway/
│   │   ├── distribution/
│   │   ├── ingestion/
│   │   ├── observability/
│   │   ├── finops/
│   │   ├── evaluations/
│   │   └── governance/
│   ├── components/ui/            # Accessible reusable controls
│   ├── lib/
│   │   ├── api/                  # HTTP client and generated types
│   │   ├── auth/                 # Session and tenant context
│   │   └── capabilities/         # Typed effective actions
│   ├── styles/                   # Theme, spacing, typography and tokens
│   └── test/                     # Component test helpers
├── index.html
├── package.json
├── package-lock.json
├── tsconfig.json
├── vite.config.ts
├── Dockerfile
├── compose.yaml
├── .env.example
└── README.md
```

For each implemented feature, collocate pages, components, queries, API bindings and component tests under its feature directory. Expose its entry point through index.ts. Share UI controls via components/ui/. Keep the shell independent of backend availability. Use the gateway for browser requests. Place browser journeys that need several running services in root tests/e2e/. Use npm ci for reproducible installs in new projects. Preserve an established package manager if present.

### 3.4 Contracts, infrastructure and integration tests

```text
contracts/
├── http/<service>/v1/openapi.yaml
├── events/<event-name>/v1/schema.json
├── events/<event-name>/v1/examples/
├── modules/module.schema.json
└── auth/                         # Principal, scope and capability examples
packages/
├── messaging/                    # Python interface, JetStream and test adapter
└── telemetry/                    # Logging and trace propagation
infrastructure/
├── compose.yaml                  # Shared PostgreSQL and NATS
├── postgres/                     # Database and role provisioning
├── nats/                         # ACLs, streams, limits and bootstrap
└── scripts/                      # Local setup, seed and verification
tests/
├── contracts/                    # Compatibility and manifest checks
├── integration/                  # Multi-service workflows
├── resilience/                   # Replay, restarts and duplicate delivery
├── deployment/                   # Profile combinations and upgrades
└── e2e/                          # Playwright journeys and configuration
docs/
├── architecture/
├── adr/
├── runbooks/
└── implementation-tracker.md
```

Expand angle-bracket names to actual identifiers. The lead owns shared schema changes. Service owners submit proposed contract changes with examples and compatibility tests. Validate live FastAPI schemas against the reviewed HTTP contracts and regenerate client types deterministically. Fail CI on drift. Keep fixture data synthetic. Never place billing, access policy or shared persistence models in packages/.

### 3.5 Wiring and baseline acceptance

- Use root compose.yaml to include infrastructure/compose.yaml and each implemented project's compose.yaml. Use Docker Compose's top-level include with paths relative to the included file's project directory for its local resources. Pin and document a supporting Compose version. Declare each shared resource once. Validate cross-project references against the assembled model. Keep test and source overlays opt-in.
- Give every backend a module.yaml validated against contracts/modules/module.schema.json. Include the service ID, release version, core or optional status, profile, required and optional dependencies, health endpoint, routes, required actions and supported event versions. Keep tenant grants and secrets out of manifests. The manifest describes a module. Runtime checks determine who can use it.
- For a new module, add the project, its contract, its profile and its frontend feature when it has a user-facing workflow. The lead registers the Compose include and route mapping. A previously shipped module must activate through deployment and an entitlement change alone.
- Build each image from a clean checkout. If it needs packages/ or contracts/, use explicit build contexts or a repository-root build context with narrow COPY paths. Never depend on another service's source, a developer's local virtual environment or the host's node_modules.
- Before parallel work begins, the lead commits one runnable reference project, the naming rules, schemas and shared fixtures. Document scope boundaries in AGENTS.md. Include only existing Compose files in the root configuration as projects land. Do not create empty services to satisfy the tree.
- Add CI checks for cross-service Python imports, missing project files, duplicate module IDs, missing profile assignments, contract drift and invalid Compose configurations. Run docker compose config for Core, each optional profile alone with Core, and all profiles together. Then run the boot and isolation tests in section 9.

### 3.6 Stack and service boundaries

- Use Python 3.12+, FastAPI, Pydantic, SQLAlchemy 2, Alembic, PostgreSQL, uv, pytest, Ruff and a type checker. Use supported compatible versions, pinned images and committed lockfiles. Prefer a small number of well-chosen libraries. Use React with strict TypeScript, Vite, React Router, TanStack Query, accessible components, Tailwind CSS, Vitest and Playwright. Keep all runtime and test dependencies in containers.
- Each backend project has its own pyproject.toml, uv.lock, src/, tests/, Dockerfile, configuration, README and versioned API. Stateful services own their database, credentials and migrations. Stateless services need no dummy database. Build and release each image separately. Keep domain logic independent of transport adapters. Avoid empty layers for simple operations.
- One local PostgreSQL container may host separate logical databases with restricted roles. No cross-service table access, foreign keys, shared ORM models or internal Python imports. Use versioned APIs or data derived from events. Keep shared packages small, versioned, technical and independently consumable. Test builds from a clean checkout with only declared dependencies.
- Core runs with frontend, API gateway, identity, licensing, registry, PostgreSQL and NATS JetStream. Optional profiles correspond to each remaining service. Treat model-gateway as infrastructure for live inference, with a separate image and profile. Runtime includes a deterministic local test provider and can execute a published version without Studio or live inference.
- Keep the React shell as one deployable application with lazy feature routes and a typed module registry. Prebuilt screens become available as capabilities change. Document that adding entirely new UI code requires a frontend release. Backend version changes compatible with existing contracts must work independently.
- Maintain a machine-readable module manifest for each service covering ID, version, routes, required core services, optional integrations, entitlements, readiness and supported contract versions. Use it to check Compose, API routing and UI consistency. Route only to trusted configured service destinations. No Docker socket access. Optional endpoints must recover when services start late.
- Define dependencies per operation. Studio can edit without Runtime. Marketplace can list without Studio. FinOps and Observability consume usage independently. Evaluations can score saved test cases without live execution. An unavailable optional capability should affect only the dependent action. Avoid hard Compose dependencies across optional profiles.

## 4. Core, licensing and tenant isolation

Identity owns users, organizations, memberships and roles. Use established auth libraries, secure password hashing and server-verified sessions or tokens. Provide development-only sign-in for two synthetic tenants with admin, builder and viewer roles, plus a distinct platform operator. Never trust arbitrary tenant IDs, role headers or client-supplied entitlements. Strip spoofable forwarding headers and authenticate service calls.

Licensing owns plans, module grants, validity windows, limits, status, changes and audit history. Support grant, expiry, suspension, revocation and reactivation. Model each commercial module independently. Provide a local operator screen and API for grant changes. Tenant admins may view their plan without granting themselves paid features. Keep commercial license grants separate from model usage charges. Implement entitlements and usage metering now. Keep payment collection and actual invoicing outside local scope.

Expose GET /api/v1/me/capabilities with module availability, tenant entitlement, actor permissions, effective actions and safe reason codes. Distinguish unavailable, unlicensed, forbidden and available. Show appropriate UI for each. Enforce access in the target service as well as the gateway, including internal calls, background jobs, replay, exports and MCP. Do not rely on hidden UI or Compose profiles. Enforce quotas atomically. Document units and reset windows.

For the first release, check current grants on protected actions, including worker execution. Fail closed when a required decision is unavailable. Document any bounded caching, invalidation and maximum revocation delay. Preserve permitted historical data on revocation, stop new work and deny protected reads. Keep a tenant-scoped record of skipped periods so an explicit authorized backfill can recover eligible usage later. Never block a shared consumer indefinitely on a tenant with no license.

Require tenant scoping in all queries, uniqueness keys, event consumers, pagination, caches and file references. Clear browser query caches on logout and tenant changes. Test cross-tenant access using valid IDs from the other tenant. Redact sensitive inputs in logs and event payloads. Use least-privilege service credentials, restricted broker subjects, loopback-only published development ports and non-root application containers. Never commit secrets.

## 5. Contracts, messaging and historical data

Use REST under /api/v1 for immediate reads, commands and authorization decisions. Publish OpenAPI contracts, a common structured error format, cursor pagination, UTC timestamps and idempotency keys for retryable writes. Use timeouts and bounded retries only where safe. Propagate correlation IDs through API calls, events and logs. Use SSE for live run status if helpful.

Use NATS JetStream as the initial broker behind a small Python adapter. Include an in-memory test double for unit tests. Run integration tests against actual JetStream. Keep broker types out of domain code. Keep synchronous decisions such as mandatory approvals on the request path.

- Define versioned JSON schemas and examples in contracts/. Use an envelope with event_id, type, schema_version, tenant_id, occurred_at, producer, correlation_id, causation_id and data. Validate producer identity and tenant scope. Prefer additive changes. Test compatibility against prior supported versions.
- Suggested subjects include agent.version.published.v1, run.completed.v1, usage.recorded.v1, session.imported.v1, license.changed.v1 and evaluation.completed.v1. Document who owns each fact. Only usage.recorded.v1 feeds cost calculations. Session and run summaries never create extra usage charges.
- Use file-backed, limits-based retention for domain events with explicit age and byte limits. Give each consuming service its own durable pull consumer. Replicas of the same service share that consumer. Reserve work queues for jobs with one logical handler. Explicitly acknowledge after committing results. Expect duplicate and out-of-order delivery.
- Persist domain changes and outbox rows in one transaction. Publish with stable IDs, wait for broker acknowledgement, then mark sent. Deduplicate with an inbox or equivalent unique constraint in the consumer's transaction. Provide bounded retries with backoff, a durable failed-event path, safe replay, and diagnostics for lag, retries and outbox age. Test a crash between commit and acknowledgement.
- Store authoritative usage facts in the source service. Runtime owns native inference usage. Ingestion owns imported usage. Model Gateway returns provider data to Runtime and must not publish a second billable copy. Carry stable tenant-scoped source, session, invocation and usage IDs. Reconcile known overlapping sources using authoritative invocation IDs. Flag ambiguous overlap and keep it out of confirmed totals until reconciled.
- Implement authenticated, tenant-scoped, paginated usage export from each source with stable cursors and a snapshot boundary. Backfill and live delivery must converge using the same usage keys even when they overlap. Allow explicit historical entitlement windows. Respect source retention and deletion. Report incomplete coverage when a source is unavailable or history has expired. JetStream is a bounded replay buffer. Do not make six-month cost reporting depend on six months of broker retention.

## 6. Implement each product module

### Registry and Marketplace

Registry is the canonical catalog for identity, owner, team, description, tags, provenance, lifecycle, visibility and immutable published version references. Allow native, external and partner entries. Manual registration must work with Core alone. Keep external registration distinct from proof that the platform can execute that agent. Support importing a validated A2A Agent Card from an uploaded JSON file and reviewing it before registration. Treat external descriptions as untrusted.

Marketplace owns listings and discovery. Support publish, withdraw, search by name or capability, filter by team, category and provider, inspect a version and launch an authorized action. Enforce visibility on details, search and launch. Provide initial sync from Registry plus event updates so a late deployment sees existing data. Block access to withdrawn or restricted versions even when a listing is stale.

### Studio, Runtime and Model Gateway

Studio manages drafts with name, instructions, model choice, approved tools, input schema and test inputs. Publish a validated immutable snapshot to Registry through a versioned API. Reverting creates a new version. Never store credentials in definitions or expose private instructions in public catalog responses.

Runtime accepts an agent ID, exact version and input, verifies access and policy, loads the published snapshot and persists run state. Return a run ID and support status, output, error, timeout and cancellation. Record provider, model, latency, version and token usage. Demonstrate one safe built-in tool over seeded data. Constrain tool permissions and execution time. Do not execute arbitrary uploaded code. A repeated idempotency key must not issue a second provider request. Handle uncertain provider outcomes without blind retries.

Model Gateway provides an original provider interface and optional live OpenAI and Anthropic adapters. Verify current provider documentation, keep keys server-side, normalize errors and usage, and test with synthetic HTTP responses. Local mode must work without keys or network inference. Label deterministic outputs and simulated usage in the UI. Keep model selection independent of the user-facing channel.

### Ingestion

Use https://github.com/kenn-io/agentsview only as a behavioral reference for discovering sessions, reading new records, normalizing provider-specific usage and showing import progress. Study public documentation and observable behavior. Record a brief independent behavior specification and reference links in ingestion/README.md. Write original Python, tests, fixtures, data models and UI. Do not copy, translate, vendor, port, depend on or reuse its source, tests, schemas, assets or sample data. If unavailable, proceed from this brief and document unverified assumptions.

- Implement Claude Code JSONL and Codex JSONL adapters plus a versioned normalized batch API. Keep provider parsers isolated behind a small discovery, read, normalize and checkpoint interface. Document supported formats. Use original synthetic fixtures shaped to documented or verified formats, with no private transcripts.
- Offer manual import, rescan and incremental polling. Use explicit opt-in read-only mounts for real data. Default to fixtures only. Never mount the home directory, scan unrelated paths, import browser credentials or follow links outside the approved root. Bind each source to an authorized tenant. Limit file and record sizes.
- Track source identity, file generation, byte offset and stable record IDs. Handle incomplete final lines, rotation, truncation, duplicate exports, overlapping files, schema drift, malformed records and restart. Persist normalized records, checkpoint and outbox consistently. Quarantine bad rows with sanitized diagnostics. A bad row must not stall the whole import.
- Capture provider, model, project alias, session, invocation, timing, outcome, tool name, token categories and provenance where available. Reconcile cumulative counters with per-call deltas. Separate cache reads, writes, uncached input and output without billing overlapping totals twice. Distinguish missing data from zero. Default to metadata only. Exclude prompts, outputs, tool arguments, secrets and raw paths from events and logs.
- Show last sync, sources, accepted, duplicate, skipped and failed counts, plus actionable errors and retry. Imported coding sessions are separate from native agent definitions. Allow an owner to map a source to an existing agent. Keep unmapped data visible to authorized operators.

### Observability and FinOps

Observability stores its own session and run projections. Provide date, agent, source, provider, model and status filters, session details, usage trends, success rate and p95 latency. Show metric denominators and data freshness. Distinguish missing telemetry from zero activity. Enable drill-down from aggregates to supporting usage records.

FinOps consumes usage directly. Support effective-dated price tables, per-model token categories, currency, monthly budgets, threshold warnings and cost breakdown by team, agent, model, source and date. Use decimal arithmetic and explicit rounding rules. Preserve the applied rate version. Separate provider-reported cost, estimated cost and unpriced usage. Repricing must be audited. Do not imply estimates are invoices. Budgets are advisory unless an atomic pre-execution spending reservation is implemented and tested.

### Evaluations and Governance

Evaluations owns test datasets, versioned deterministic checks, pass rates, case-level results and version comparisons. Include a working exact-match or structured-field evaluator, a deliberately failing case and a regression test. Support evaluation of supplied outputs without Runtime. Live evaluations require the appropriate execution capability and explicit authorization.

Governance owns policy definitions, approval requests, reviewer decisions and a tenant-scoped audit trail. Implement one real publish or distribution gate with a separate reviewer and an exact version binding. Enforce it in the backend. A newly edited version needs its own decision. Keep baseline access control in Core. If a tenant requires approval, persist that requirement in Core and deny the protected action if Governance is offline or its license lapses. A tenant without that rule must keep its ordinary workflow.

### Distribution

Host execution in Agent OS. Implement an authenticated local MCP server using a supported SDK and test with an actual MCP client over HTTP. Support authorized discovery, invocation of a pinned approved version and run status. Recheck access at invocation. Validate arguments, bound results and audit usage. Include channel configuration, setup status, connection test, disable and revoke. Keep a local test credential distinct from any production authorization integration.

Verify current official documentation for ChatGPT, Claude and Microsoft 365 Copilot via Copilot Studio. Provide channel-specific setup instructions, supported configuration artifacts and clear prerequisites for external HTTPS access, authentication, admin consent and review. Distinguish configured, locally verified, externally verified and published. Only set verified states from evidence. Do not invent platform APIs, assume universal native hosting or claim store publication. Keep external calls off by default. Record what needs real credentials or provider approval. A2A server-side delegation can follow the initial Agent Card import.

## 7. React experience

Build a polished, restrained enterprise application in English. Optimize for the daily tasks of an agent builder, an operator investigating cost and a colleague trying to find an agent. Use meaningful labels, crisp typography, quiet neutral surfaces, one accent color, consistent spacing, high-contrast focus states and accessible controls. Avoid marketing sections, ornamental charts, excessive cards and placeholder buttons.

- Provide a collapsible sidebar grouped by work, a tenant switcher for authorized memberships, search, breadcrumbs and a clear primary action. Core-only users should land on a useful Registry. Show licensed capabilities in context. Put unavailable add-ons and reasons in a module management view. Avoid broken links and empty dashboard panels.
- Use a searchable table and compact cards for discovery. An agent detail view connects owner, versions, approved channels, run history, evaluations and cost when available. A builder should be able to edit a draft and test it side by side. Show the exact version and execution mode beside the output.
- Make ingestion progress and errors actionable. Charts must use API-backed data and support drilling into filtered records. Include loading, empty, error, partial-data, permission-denied, offline, unsaved-change and success states. Persist useful filters in the URL. Display units, time zones and freshness. Keep simulated data visibly labeled.
- Check keyboard navigation, form labels, screen-reader names, contrast and responsive layouts. Use Playwright at desktop and narrow mobile widths. Inspect screenshots, fix clipping, overflow and unreadable states, then rerun. Ship no hardcoded dashboard totals or pretend integrations.

## 8. Local operation and independent release

Make the following commands work from a clean clone. Provide safe defaults with local-only generated development secrets and idempotent bootstrap. Docker Engine with Compose v2 should suffice. Make targets may wrap the commands. Document the minimum tested Compose version, URLs, sign-in, fixtures and resource needs.

```bash
docker compose up -d --build --wait
docker compose --profile ingestion --profile observability up -d --build --wait
docker compose --profile finops up -d --build --wait
docker compose --profile studio --profile runtime --profile marketplace up -d --build --wait
docker compose --profile "*" up -d --build --wait
docker compose ps
```

Use the wildcard only for the product stack. Keep test runners, destructive reset jobs and opt-in host mounts in separate Compose files. Never start real paid inference, host-data import or public tunnels via the wildcard. Include health checks, explicit migration ordering, named volumes, safe startup retries and graceful shutdown. Avoid fixed container names. Provide service-specific start, upgrade, stop and rollback instructions. Show how to add or stop a single module without stopping Core. Document that enabling a new profile does not automatically remove previously started containers. Test isolated combinations in clean project namespaces.

Provide make demo, make lint, make test, make integration, make e2e, make verify and make down, with documented Docker equivalents. Preserve persistent volumes by default. Only reset an explicitly isolated test project or an explicitly requested disposable demo. Make migrations and seed data repeatable. Keep the frontend and gateway on a single browser origin where practical.

Implement CI using the repository's existing system, or GitHub Actions for a new GitHub repo. Use a parallel matrix for affected project lint, types, tests and independent image builds. Include reverse dependencies of changed shared packages and contracts. Tag images by service and immutable revision. Support rolling one module forward or back with compatible migrations. Add a separate integration job for profile combinations. Provide a documented parallel build and local rollout command for selected independent modules. Deploy only to the local Compose environment in this task.

## 9. Delivery order and acceptance gates

Keep independent sessions progressing while the lead integrates these milestones. Complete a usable slice before increasing scope. Continue through all three in the same assignment where resources permit.

**M1 — Core and usage.** Verify login, two-tenant isolation, Registry, grants, import, session views, incremental sync and late FinOps activation. This is the first working checkpoint.

**M2 — Build and discover.** Verify create, publish, list, search, run, trace and cost for a pinned agent version. Demonstrate an external entry, a native entry and operation without optional sibling services.

**M3 — Govern and distribute.** Verify an evaluation failure, approval enforcement, a local MCP invocation, access revocation, setup guides and a full-stack restart. Verify all release checks below on the integrated commit.

Use reproducible automated tests with real PostgreSQL, NATS, service APIs and browser interactions for integration paths. Require these cases.

| Case | Evidence required |
|---|---|
| Core isolation | Clean Core starts with every optional container absent. Registry works. Each optional profile starts separately with Core. All profiles together pass readiness. |
| Progressive release | Add FinOps to a running ingestion installation. Capture unrelated container IDs before and after. Only the new module and its own setup jobs should start. Verify UI availability without rebuilding the shell. |
| Licensing | Grant, expire and revoke a module for tenant A. Show tenant B cannot use it via direct HTTP, workers, exports or MCP. Verify role restrictions independently. Test a required policy service outage. |
| Ingestion | Reimport the same files, append a partial line, complete it, rotate a file and restart. Assert exact expected unique usage counts. Test malformed rows and privacy redaction. |
| Cost arithmetic | Use synthetic rates of USD 2 per million uncached input tokens and USD 8 per million output tokens. For 1,000 uncached input and 250 output, assert USD 0.004 before display rounding. Replay, reimport and backfill concurrently. The total must remain USD 0.004. Also test cache pricing, unknown rates and price changes. |
| Failure recovery | Stop a consumer, publish, restart and verify catch-up. Simulate broker unavailability and outbox recovery. Exercise an expired retention window with source backfill. Verify no duplicate side effects. |
| Version integrity | Publish v1, edit v2 and execute v1. Verify original behavior and pricing provenance. Withdraw v1 and confirm denied launch. Reject reused approval for v2. |
| User journeys | Run the five opening workflows through browser tests where applicable, plus an actual MCP client. Capture screenshots of discovery, Studio, usage, licensing and approval. Check errors and empty states. |
| Independence | Rebuild and restart one service alone. Prove unrelated functionality remains usable. Verify database permissions prevent cross-service reads and contracts remain compatible. |

## 10. Handoff

Deliver working code and one reviewed integration branch or pull request if repository permissions allow. Include a concise README with a five-minute demo, service matrix, architecture and sequence diagrams, schema examples, environment reference, migration and recovery guide, test commands and instructions for adding a new licensed module. Keep AGENTS.md useful for future parallel work.

Report the integrated commit, workstream results, exact verification commands and outcomes, screenshots, local URLs, demo access, remaining risks and externally unverified integrations. Distinguish implemented and tested, implemented but unverified, and deferred. If Docker is unavailable, run every feasible check, prepare reproducible CI and identify which acceptance cases still need execution. If a hard limit interrupts the work, preserve the last working milestone, record failing tests and provide exact continuation tasks. Do not mark unfinished modules complete or produce empty service shells to inflate coverage.

Begin with the repository inspection and shared baseline, then launch the parallel workstreams and carry the implementation through verification.
