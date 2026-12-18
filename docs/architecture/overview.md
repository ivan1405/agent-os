# Architecture overview

Agent OS runs as independently deployable modules behind one gateway. Each
module owns its database and publishes facts as versioned events.

```text
Browser ──► api-gateway ──► identity, licensing, registry          (Core)
  MCP   ──►     │       ──► marketplace, studio, runtime, ...      (optional profiles)
                │
                └─ verifies nothing itself: services verify tokens and licences

Services ──HTTP /internal/v1──► identity (JWKS, service tokens), licensing (decisions),
                                registry (versions, access checks), governance (approvals)
Services ──outbox──► NATS JetStream stream EVENTS ──durable consumers──► projections
Each stateful module ──► its own PostgreSQL database and role
```

## Request path

1. The browser signs in through identity and receives `agentos_at` (15 min)
   and `agentos_rt` (8 h, rotated) cookies.
2. The gateway strips identity-spoofing headers and forwards the request to
   the owning module by route prefix from the module catalog.
3. The module verifies the Ed25519 token against identity's JWKS, checks the
   manifest action's minimum role, then asks licensing for the tenant's
   entitlement if the action is licensed. No decision means deny.

## Event path

1. A module writes its state change and an outbox row in one transaction.
2. The relay publishes with the event id as `Nats-Msg-Id` (broker dedupe) and
   marks the row sent after the acknowledgement.
3. Each consuming module has one durable pull consumer per event type and
   records processed event ids in its inbox table in the handler's
   transaction. Failed handlers retry with backoff, then dead-letter.
4. NATS permissions come from the manifests: a module can publish only its
   own events and read only its own consumers.

## Deployment

`compose.yaml` includes `infrastructure/compose.yaml` and one fragment per
module. Optional modules sit in Compose profiles. Provisioning creates
secrets, databases, roles and broker users for every module in
`contracts/modules/catalog.json`, so releasing a module later starts only that
module's containers; a licence grant then enables it per tenant.

Decisions are recorded in [`docs/adr/`](../adr/).
