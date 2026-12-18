import { DEV_TENANTS } from "@/features/identity/devAccounts";
import type { Grant } from "@/features/licensing/api";

export type MockGrant = Grant;

const OPTIONAL = [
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

export function seedGrants(): MockGrant[] {
  const [northwind, contoso] = DEV_TENANTS;
  const grants: MockGrant[] = [];
  let n = 1;
  for (const module_id of OPTIONAL) {
    grants.push({
      id: `grant_${String(n++).padStart(3, "0")}`,
      tenant_id: northwind.id,
      module_id,
      status: "active",
      starts_at: "2026-11-01T00:00:00Z",
      expires_at: "2027-10-31T23:59:59Z",
      granted_by: "Platform Operator",
    });
    grants.push({
      id: `grant_${String(n++).padStart(3, "0")}`,
      tenant_id: contoso.id,
      module_id,
      status: module_id === "finops" ? "expired" : "active",
      starts_at: "2026-06-01T00:00:00Z",
      expires_at: module_id === "finops" ? "2026-11-30T23:59:59Z" : "2027-05-31T23:59:59Z",
      granted_by: "Platform Operator",
    });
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
      (g) => g.tenant_id === tenantId && g.module_id === moduleId && g.status === "active",
    ) ?? null
  );
}
