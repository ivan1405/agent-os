# Implementation tracker

Base branch for all work: `integration`. Final hand-off: one PR from
`integration` to `main`, merged by the repository owner.

## Decisions

- Python 3.13 and `uv` for every service; each module has its own lockfile.
- Ed25519 JWTs issued by identity and verified locally by each service;
  licensing checked on every protected request and fails closed.
- NATS JetStream stream `EVENTS` with subjects `events.<type>.v<major>`;
  per-module broker users whose permissions come from `module.yaml`.
- Transactional outbox and inbox tables in each module's own database.
- Frontend design: pending choice between the three prototypes.

## Workstreams

| Owner | Scope | Branch | Session | Status | Evidence | Blockers |
| --- | --- | --- | --- | --- | --- | --- |
| Lead | contracts, packages, infrastructure, CI, integration | `integration` | — | in progress | packages: service-kit 8, auth 25, messaging 22 tests | — |
| A | identity, licensing, api-gateway | — | — | not started | — | — |
| B | registry, marketplace | — | — | not started | — | — |
| C | ingestion | — | — | not started | — | — |
| D | observability, finops | — | — | not started | — | — |
| E | studio, runtime, model-gateway | — | — | not started | — | — |
| F | distribution | — | — | not started | — | — |
| G | evaluations, governance | — | — | not started | — | — |
| H | frontend | — | — | waiting for design choice | — | — |
| I | tests | — | — | not started | — | — |
