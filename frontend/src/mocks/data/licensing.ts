/** AGENTOS_MOCK_LAYER — licence grants as contracts/http/licensing/v1 returns them. */
import { DEV_TENANTS, DEV_USERS } from "@/features/identity/devAccounts";
import type { licensing } from "@/lib/api/generated";

export type MockGrant = licensing.components["schemas"]["GrantOut"];

export const OPTIONAL_MODULES = [
  "marketplace",
  "studio",
  "runtime",
  "model-gateway",
  "distribution",
  "ingestion",
  "observability",
  "finops",
  "evaluations",
  "governance",
];

export const OPERATOR_ACTOR = `user:${DEV_USERS.find((u) => u.platform_operator)?.id ?? "operator"}`;

export function seedGrants(): MockGrant[] {
  const [northwind, contoso] = DEV_TENANTS;
  const grants: MockGrant[] = [];
  let n = 1;
  const grant = (
    tenant_id: string,
    entitlement: string,
    status: MockGrant["status"],
    valid_from: string,
    valid_until: string,
  ): MockGrant => ({
    id: `0000000${n}-6a1e-4c00-8000-${String(n++).padStart(12, "0")}`.slice(-36),
    tenant_id,
    entitlement,
    plan_id: null,
    status,
    valid_from,
    valid_until,
    limits: {},
    reason: "Annual subscription",
    created_at: valid_from,
    updated_at: valid_from,
    created_by: OPERATOR_ACTOR,
    updated_by: OPERATOR_ACTOR,
  });
  for (const module of OPTIONAL_MODULES) {
    grants.push(
      grant(northwind.id, module, "active", "2026-11-01T00:00:00Z", "2027-10-31T23:59:59Z"),
    );
    grants.push(
      module === "finops"
        ? grant(contoso.id, module, "expired", "2026-06-01T00:00:00Z", "2026-11-30T23:59:59Z")
        : grant(contoso.id, module, "active", "2026-06-01T00:00:00Z", "2027-05-31T23:59:59Z"),
    );
  }
  return grants;
}

export function activeGrant(
  grants: MockGrant[],
  tenantId: string,
  moduleId: string,
): MockGrant | null {
  return (
    grants.find(
      (g) => g.tenant_id === tenantId && g.entitlement === moduleId && g.status === "active",
    ) ?? null
  );
}
