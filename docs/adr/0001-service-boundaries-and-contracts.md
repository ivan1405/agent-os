# ADR 0001: Service boundaries, contracts and shared packages

Status: accepted (2026-12-18)

## Decision

- One top-level directory per deployable module, each a separate `uv`
  project with its own lockfile, image, database and Compose fragment.
- Modules communicate only through `contracts/http` (OpenAPI) and
  `contracts/events` (JSON Schema, envelope v1). No cross-module imports.
- `packages/` holds technical code only: service kit, auth verification and
  messaging. Domain, billing and access-policy code stays in its module.
- `module.yaml` declares routes, actions (minimum role, licensed) and events;
  the generated catalog drives gateway routing, licensing and provisioning.

## Consequences

- A module can be rebuilt and redeployed alone; contract changes need a
  version bump or an additive change.
- Shared packages are path dependencies, so a package change requires
  relocking each dependent module.
