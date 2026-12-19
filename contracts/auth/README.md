# Authentication and authorization contract

## Who issues what

| Token | Issuer | Carried by | Lifetime |
| --- | --- | --- | --- |
| Access token (user) | `identity` | `agentos_at` HttpOnly cookie, or `Authorization: Bearer` for API clients | 15 minutes |
| Refresh token (user) | `identity` | `agentos_rt` HttpOnly cookie scoped to `/api/v1/auth` | 8 hours, rotated on use, revocable |
| Service token | `identity` | `Authorization: Bearer` between services | 5 minutes |

Access and service tokens are EdDSA (Ed25519) JWTs. Every service verifies them
itself against the identity JWKS at `http://identity:8000/internal/v1/jwks`.
Services never trust identity, tenant or role headers. The gateway strips
`X-Tenant-Id`, `X-User-*`, `X-Role*`, `X-Entitlement*`, `X-Principal*` and
`X-Forwarded-*` from inbound requests before forwarding.

## Claims

```json
{
  "iss": "agentos-identity",
  "aud": "agentos",
  "typ": "access",
  "sub": "3b0f...user uuid",
  "tid": "tenant uuid, the active tenant",
  "role": "viewer | builder | admin",
  "op": false,
  "sid": "refresh session uuid",
  "iat": 0,
  "exp": 0,
  "jti": "uuid"
}
```

Service tokens use `typ: "service"`, `sub: "service:<module id>"` and carry no
`tid` or `role`. A service acting for a tenant passes the tenant in the request
body or path, and the callee checks that the service is allowed to act for
tenants on that route. Services must never accept a service token where a user
decision is required unless the route is documented as internal.

## Roles and actions

Tenant roles rank `viewer < builder < admin`. The platform operator (`op:
true`) manages licenses and tenants and holds no tenant data rights by
default. Each module lists its actions with a `min_role` in `module.yaml`.

## Capabilities

`GET /api/v1/me/capabilities` (gateway) returns, for the active tenant, every
known module with three independent facts, see
[`capabilities.example.json`](capabilities.example.json):

- `available`: the module is deployed and ready.
- `licensed`: the tenant holds an active grant (core modules are always licensed).
- `actions`: the actions the current principal may perform.

The UI uses capabilities only to show or hide features. Services enforce
authorization and licensing on every request and in workers.

## Entitlement checks

Before a licensed action, a service asks licensing:

`GET http://licensing:8000/internal/v1/entitlements/{tenant_id}/{entitlement}`
with a service token. Licensing answers `{"status": "active" | "none" |
"expired" | "suspended" | "revoked", "valid_until": ..., "limits": {...}}`.
Any answer other than `active`, an error or a timeout denies the action (fail
closed) with `403 module_not_licensed` or `503 dependency_unavailable`. The first
release does not cache decisions.

## Development accounts

[`dev-accounts.json`](dev-accounts.json) holds the development password
(`agentos-dev`), the `workspace` tenant (Local) identity creates for your own sign-in
when `AGENTOS_ENV=development`, and the synthetic tenants and users it seeds only with
`AGENTOS_SAMPLE_DATA=on` (the test stacks). Licensing licenses the same tenants in
development. None of it exists outside development.
