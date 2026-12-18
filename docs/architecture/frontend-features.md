# Frontend feature interface

The shell (`frontend/src/app`) owns layout, sign-in, tenant switching,
navigation and routing. Each module UI is a feature under
`frontend/src/features/<module>/` that exports one descriptor. The shell
shows a feature only when the capabilities endpoint
(`GET /api/v1/me/capabilities`, see `contracts/auth/capabilities.example.json`)
reports the module as `available` and `licensed`, and hides or disables
actions the principal's role does not allow.

```ts
export interface FeatureModule {
  /** Module id from module.yaml. */
  id: string;
  /** Sidebar entry; omit for features without a page. */
  nav?: { label: string; group: "Build" | "Operate" | "Govern" | "Admin"; icon: string; path: string };
  /** Routes mounted under the shell's router. */
  routes: RouteObject[];
  /** Actions the feature needs; used to gate buttons, not to enforce access. */
  actions: string[];
}
```

- Server state uses TanStack Query with keys that start with the tenant id
  (`[tenantId, "registry", "agents", filters]`), so switching tenants never
  shows another tenant's cache.
- Filters, sort and pagination cursors live in the URL search params.
- Every page handles loading, empty, error, partial data
  (`freshness.partial`), permission denied, module unavailable, offline,
  unsaved changes and success states.
- A licence change is picked up on the next capabilities refresh without
  rebuilding the frontend.
