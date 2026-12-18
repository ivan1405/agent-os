# ADR 0002: Tokens, licensing decisions and events

Status: accepted (2026-12-18)

## Decision

- Identity issues Ed25519 JWTs (user access 15 min, service 5 min) and
  rotating refresh tokens. Every service verifies tokens locally against the
  identity JWKS; nothing trusts forwarded identity headers.
- Licensing is asked on every licensed action, including worker execution,
  with no caching. When licensing is unreachable, the action fails with
  `503 dependency_unavailable`; revocation takes effect on the next request.
- NATS JetStream stream `EVENTS` (file storage, 30 days, 1 GiB, 2-minute
  duplicate window) carries `events.<type>.v<major>`. Producers use a
  transactional outbox; consumers use durable pull consumers and an inbox
  table. JetStream is a replay buffer, not the system of record: long-range
  backfills read the source module's usage export.

## Consequences

- One extra HTTP call per licensed request in exchange for immediate
  revocation; revisit with bounded caching if latency requires it.
- Per-module broker users mean a new module needs a catalog entry before its
  broker user exists.
