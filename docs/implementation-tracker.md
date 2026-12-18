# Implementation tracker

Base branch for all work: `integration` (baseline 024b643, infrastructure 194f7bc). Final hand-off: one PR from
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
| Lead | contracts, packages, infrastructure, CI, integration | `integration` | — | in progress | packages 59 tests, bootstrap 7 tests, Compose infra boots | — |
| A | identity, licensing, api-gateway | `devin/1797623657-core-identity-licensing-gateway` | [46b11149](https://parser.devinenterprise.com/sessions/46b111495bd846f7be2845adde17df40) | merged ([#9](https://github.com/ivan1405/agent-os/pull/9)) | identity 53, licensing 50, gateway 42 tests; login and capabilities through the gateway | — |
| B | registry, marketplace | `devin/1797623655-registry-marketplace` | [ba8666fe](https://parser.devinenterprise.com/sessions/ba8666fe5cb047d3a6473550bb7e207d) | merged ([#3](https://github.com/ivan1405/agent-os/pull/3), [#11](https://github.com/ivan1405/agent-os/pull/11), [#19](https://github.com/ivan1405/agent-os/pull/19)) | registry 65, marketplace 44 tests; live schema matches | — |
| C | ingestion | `devin/1797623659-ingestion` | [2248eff6](https://parser.devinenterprise.com/sessions/2248eff6d3554e15840dd56b0eef4c4d) | merged ([#4](https://github.com/ivan1405/agent-os/pull/4), [#14](https://github.com/ivan1405/agent-os/pull/14)) | 81 tests; live schema matches; W3 passes | — |
| D | observability, finops | `devin/1797623857-observability-finops` | [62a12b20](https://parser.devinenterprise.com/sessions/62a12b20917745aebe4004795dbd7e3c) | merged ([#5](https://github.com/ivan1405/agent-os/pull/5), [#10](https://github.com/ivan1405/agent-os/pull/10), [#24](https://github.com/ivan1405/agent-os/pull/24)) | finops 62, observability 57 tests; W4 passes in an isolated stack | observability has no session/run history export, so its backfill covers usage only |
| E | studio, runtime, model-gateway | `devin/1797623658-workstream-e` | [21c4f280](https://parser.devinenterprise.com/sessions/21c4f28047424d8fa1d428da1a11fa84) | merged ([#13](https://github.com/ivan1405/agent-os/pull/13), [#16](https://github.com/ivan1405/agent-os/pull/16), [#22](https://github.com/ivan1405/agent-os/pull/22)) | studio 64, runtime 117, model-gateway 55 tests; live schema matches | live providers verified only against synthetic responses |
| F | distribution | `devin/1797623659-distribution` | [47240f35](https://parser.devinenterprise.com/sessions/47240f3518b14b4aaf7c2f3adffbea6f) | merged ([#7](https://github.com/ivan1405/agent-os/pull/7), [#15](https://github.com/ivan1405/agent-os/pull/15), [#18](https://github.com/ivan1405/agent-os/pull/18)) | 131 tests; W5 passes in the assembled stack | local credentials act with the issuer's role until revoked or expired |
| G | evaluations, governance | `devin/1797623661-evaluations-governance` | [24ce32f8](https://parser.devinenterprise.com/sessions/24ce32f887dd4330974ea3908ee51786) | merged ([#1](https://github.com/ivan1405/agent-os/pull/1)) | governance 75, evaluations 74 tests; both profiles boot healthy | identity approval requirements (A), runtime executions (E) |
| H | frontend | `devin/1797623708-frontend` | [57e8c0b3](https://parser.devinenterprise.com/sessions/57e8c0b3d7914fbebcca9a77f1a8fd45) | merged ([#12](https://github.com/ivan1405/agent-os/pull/12), [#21](https://github.com/ivan1405/agent-os/pull/21)); follow-up in progress | 47 tests; Usage, Budgets and Ingestion on published contracts against the real stack | Registry, Marketplace, Studio, Runs, Channels, Members and Licensing still on provisional mocks; theme A default pending owner choice |
| I | tests | `devin/1797623663-tests-suites` | [d2451636](https://parser.devinenterprise.com/sessions/d2451636126743519e3b69ca61d82e34) | merged ([#2](https://github.com/ivan1405/agent-os/pull/2), [#6](https://github.com/ivan1405/agent-os/pull/6), [#17](https://github.com/ivan1405/agent-os/pull/17), [#20](https://github.com/ivan1405/agent-os/pull/20), [#25](https://github.com/ivan1405/agent-os/pull/25)) | contracts 275; integration 13 passed in an isolated stack; deployment/resilience 48 passed | frontend journeys not written |
