# Frontend (workstream H)

React web UI for Agent OS: strict TypeScript, Vite, React Router, TanStack Query, Radix primitives,
Tailwind v4, Vitest + Testing Library, Playwright. The shell owns sign-in, tenant switching,
navigation and routing; each module UI is a feature under `src/features/<module>/` that exports one
descriptor (see `docs/architecture/frontend-features.md`).

## Run

```bash
npm ci
npm run dev            # http://localhost:5173; /api and /mcp proxied to AGENTOS_GATEWAY_URL (default :8080)
```

The dev server shows the real data of a running stack: start it first with `make up` at the
repository root. Sign in with your own account or any from `contracts/auth/dev-accounts.json` (the
sign-in page lists them in development). Append `?theme=a|b|c` to any URL to preview a design
direction.

## Themes

The three design directions are data, not component code: `src/styles/themes.css` defines the
semantic CSS variables per `data-theme`, Tailwind consumes them as utilities, and
`src/styles/themes.ts` holds per-theme preferences (such as the default discovery view). The default
is one line, `DEFAULT_THEME` in `src/styles/themes.ts`.

| Id  | Direction       | Character                                          |
| --- | --------------- | -------------------------------------------------- |
| a   | Parser navy     | Light surfaces, navy sidebar, Parser red accent    |
| b   | Operator dark   | Dense dark console, blue accent, monospace numbers |
| c   | Quiet workspace | Neutral light, card-first discovery, teal accent   |

## API clients and mocks

`npm run api:generate` regenerates `src/lib/api/generated/` from every
`contracts/http/<service>/v1/openapi.yaml`; `npm run api:check` fails when they are stale. Features
without a published contract use typed request/response shapes from the brief. The MSW mock layer in
`src/mocks/` (every file marked `AGENTOS_MOCK_LAYER`) is the fake backend of Vitest and of the
Playwright smoke suite, which serves it with `vite --mode mocks` (simulate stopped optional services
there with `localStorage["agentos.mocks.unavailable"] = "evaluations,finops"`). `npm run dev` never
loads it, and `npm run build` runs `scripts/check-dist.mjs`, which fails if mock code reaches `dist/`.

## Checks

```bash
npm run check   # api:check, typecheck, lint (ESLint + Prettier), Vitest
npm run e2e     # Playwright smoke and theme screenshots against the dev server with mocks
```

Theme screenshots (Registry, Studio and Usage in A, B and C) are written to `test-results/`.

## Container

`Dockerfile` (build context: repository root) builds the static bundle with `npm ci` and serves it
from unprivileged nginx on port 8080 as uid 10001. `nginx/default.conf` falls back to `index.html`
for client routes, caches hashed assets for a year, never caches the shell, answers `/healthz`, and
returns a JSON 404 for `/api/` (the api-gateway serves the API on the same origin and forwards every
other path to `frontend:8080`). `compose.yaml` runs it read-only with all capabilities dropped; it has
no database, secrets or published ports.

```bash
docker build -f frontend/Dockerfile -t agentos/frontend:dev .
```
