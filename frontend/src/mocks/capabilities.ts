import { DEV_USERS } from "@/features/identity/devAccounts";
import type { Role } from "@/lib/auth/types";
import type { Capabilities, ModuleCapability } from "@/lib/capabilities/types";
import { db } from "./db";
import { activeGrant } from "./data/licensing";

export const CATALOG: { id: string; kind: "core" | "optional" }[] = [
  { id: "identity", kind: "core" },
  { id: "licensing", kind: "core" },
  { id: "registry", kind: "core" },
  { id: "marketplace", kind: "optional" },
  { id: "studio", kind: "optional" },
  { id: "runtime", kind: "optional" },
  { id: "model-gateway", kind: "optional" },
  { id: "distribution", kind: "optional" },
  { id: "ingestion", kind: "optional" },
  { id: "observability", kind: "optional" },
  { id: "finops", kind: "optional" },
  { id: "evaluations", kind: "optional" },
  { id: "governance", kind: "optional" },
];

/** Minimum role per action, mirroring how module manifests declare actions. */
export const ACTIONS: Record<string, [string, Role | "operator"][]> = {
  identity: [
    ["identity.members.read", "admin"],
    ["identity.members.manage", "admin"],
    ["identity.tenants.read", "operator"],
    ["identity.approvals.read", "admin"],
    ["identity.approvals.manage", "admin"],
  ],
  licensing: [
    ["licensing.tenant.read", "admin"],
    ["licensing.grants.read", "operator"],
    ["licensing.grants.manage", "operator"],
    ["licensing.plans.manage", "operator"],
    ["licensing.audit.read", "operator"],
  ],
  registry: [
    ["registry.agents.read", "viewer"],
    ["registry.agents.register", "builder"],
    ["registry.agents.manage", "builder"],
    ["registry.versions.publish", "builder"],
    ["registry.imports.manage", "builder"],
  ],
  marketplace: [
    ["marketplace.listings.read", "viewer"],
    ["marketplace.listings.manage", "builder"],
    ["marketplace.listings.launch", "viewer"],
    ["marketplace.community.participate", "viewer"],
  ],
  studio: [
    ["studio.draft.read", "builder"],
    ["studio.draft.write", "builder"],
    ["studio.draft.publish", "builder"],
  ],
  runtime: [
    ["runtime.run.create", "viewer"],
    ["runtime.run.read", "viewer"],
    ["runtime.run.cancel", "viewer"],
    ["runtime.usage.read", "admin"],
  ],
  "model-gateway": [],
  distribution: [
    ["distribution.channels.read", "viewer"],
    ["distribution.channels.manage", "admin"],
    ["distribution.credentials.manage", "admin"],
    ["distribution.audit.read", "admin"],
    ["distribution.mcp.use", "viewer"],
  ],
  ingestion: [
    ["ingestion.sources.read", "viewer"],
    ["ingestion.sources.manage", "admin"],
    ["ingestion.connections.manage", "builder"],
    ["ingestion.imports.run", "builder"],
    ["ingestion.sessions.read", "viewer"],
    ["ingestion.mappings.manage", "admin"],
    ["ingestion.batches.submit", "builder"],
    ["ingestion.usage.export", "viewer"],
  ],
  observability: [
    ["observability.read", "viewer"],
    ["observability.backfill.run", "admin"],
  ],
  finops: [
    ["finops.cost.read", "viewer"],
    ["finops.price.read", "viewer"],
    ["finops.price.write", "admin"],
    ["finops.budget.read", "viewer"],
    ["finops.budget.write", "admin"],
    ["finops.allocation.write", "admin"],
    ["finops.people.read", "admin"],
    ["finops.platform.read", "operator"],
    ["finops.reprice.run", "admin"],
    ["finops.backfill.run", "admin"],
  ],
  evaluations: [
    ["evaluations.dataset.read", "viewer"],
    ["evaluations.dataset.write", "builder"],
    ["evaluations.run.read", "viewer"],
    ["evaluations.run.create", "builder"],
    ["evaluations.run.live", "admin"],
  ],
  governance: [
    ["governance.policy.read", "viewer"],
    ["governance.policy.write", "admin"],
    ["governance.approval.read", "viewer"],
    ["governance.approval.request", "builder"],
    ["governance.approval.decide", "admin"],
    ["governance.audit.read", "admin"],
  ],
};

const RANK: Record<Role, number> = { viewer: 0, builder: 1, admin: 2 };

export function roleIn(userId: string, tenantId: string | null): Role | null {
  if (!tenantId) return null;
  const user = DEV_USERS.find((u) => u.id === userId);
  const tenantSlug = Object.entries(db.tenants).find(([id]) => id === tenantId)?.[1].slug;
  return user?.memberships.find((m) => m.tenant === tenantSlug)?.role ?? null;
}

export function computeCapabilities(userId: string, tenantId: string | null): Capabilities {
  const user = DEV_USERS.find((u) => u.id === userId);
  const operator = Boolean(user?.platform_operator);
  const role = roleIn(userId, tenantId);
  const modules: ModuleCapability[] = CATALOG.map(({ id, kind }) => {
    const available = !db.unavailable.has(id);
    const licensed =
      kind === "core" || (tenantId !== null && activeGrant(db.grants, tenantId, id) !== null);
    // Operator actions need a platform operator; the rest need a tenant role at or above the minimum.
    const granted = (ACTIONS[id] ?? [])
      .filter(([, min]) =>
        min === "operator" ? operator : role !== null && RANK[role] >= RANK[min],
      )
      .map(([action]) => action);
    const usable = available && licensed;
    const reason = !available
      ? "unavailable"
      : !licensed
        ? "unlicensed"
        : granted.length === 0
          ? "forbidden"
          : "available";
    return { id, kind, available, licensed, actions: usable ? granted : [], reason };
  });
  return {
    tenant_id: tenantId,
    principal: { user_id: userId, role, platform_operator: operator },
    generated_at: new Date().toISOString(),
    partial: false,
    modules,
  };
}
