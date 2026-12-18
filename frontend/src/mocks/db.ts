/**
 * AGENTOS_MOCK_LAYER — development and test only. In-memory state behind the typed mock API.
 * scripts/check-dist.mjs fails the build if this marker reaches dist/.
 */
import { DEV_TENANTS } from "@/features/identity/devAccounts";
import { seedTenant, type TenantData } from "./data/seed";
import { seedGrants, type MockGrant } from "./data/licensing";

export interface MockSession {
  userId: string;
  tenantId: string | null;
}

export interface MockDb {
  session: MockSession | null;
  /** Modules the mock reports as not deployed (simulates a stopped optional container). */
  unavailable: Set<string>;
  /** Artificial latency for the browser so loading states are visible. */
  latencyMs: number;
  grants: MockGrant[];
  tenants: Record<string, TenantData>;
}

function create(): MockDb {
  return {
    session: null,
    unavailable: new Set(),
    latencyMs: 0,
    grants: seedGrants(),
    tenants: Object.fromEntries(DEV_TENANTS.map((t) => [t.id, seedTenant(t.slug)])),
  };
}

export const db: MockDb = create();

export function resetDb(patch: Partial<MockDb> = {}): void {
  Object.assign(db, create(), patch);
}

export function tenantData(tenantId: string): TenantData {
  const data = db.tenants[tenantId];
  if (!data) throw new Error(`Unknown mock tenant ${tenantId}`);
  return data;
}
