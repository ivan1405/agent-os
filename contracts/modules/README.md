# Module manifests

Every deployable module has a `module.yaml` at its project root that validates
against [`module.schema.json`](module.schema.json).

| Field | Meaning |
| --- | --- |
| `kind` | `core` modules run in every installation. `optional` modules run only in their Compose `profile` and require a tenant grant for `entitlement`. |
| `service` | Container DNS name, port, readiness path, and whether the module owns a database or a worker. All services listen on port 8000 inside the network. |
| `routes` | Public prefixes the API gateway forwards. The gateway rejects any path that no manifest claims. |
| `dependencies` | `required` modules must be healthy for the module to be ready. `optional` modules may be absent; callers degrade and report partial data. |
| `actions` | Every protected action, its minimum role and whether it needs a license. Services enforce this list; the gateway reports it in `/api/v1/me/capabilities`. |
| `events` | Event types the module publishes or consumes, as `<type>.v<major>`. Broker permissions are generated from this list. |
| `ui` | Optional navigation entry the frontend shows when the capability is available. |

Manifests never hold tenant grants, secrets, prompts or per-tenant settings.
Images embed their own `module.yaml`; the gateway and the infrastructure
bootstrap build a catalog from all manifests at image build time.

Roles rank `viewer < builder < admin`. `operator` is the platform operator,
which is not a tenant role.
