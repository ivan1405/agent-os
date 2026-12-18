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
export const ACTIONS: Record<string, [string, Role][]> = {
  identity: [
    ["identity.me.read", "viewer"],
    ["identity.members.read", "admin"],
    ["identity.members.write", "admin"],
  ],
  licensing: [
    ["licensing.module.read", "viewer"],
    ["licensing.grant.read", "admin"],
  ],
  registry: [
    ["registry.agent.read", "viewer"],
    ["registry.agent.write", "builder"],
  ],
  marketplace: [
    ["marketplace.listing.read", "viewer"],
    ["marketplace.listing.install", "builder"],
  ],
  studio: [
    ["studio.draft.read", "builder"],
    ["studio.draft.write", "builder"],
    ["studio.draft.publish", "builder"],
  ],
  runtime: [
    ["runtime.run.read", "viewer"],
    ["runtime.run.create", "builder"],
  ],
  "model-gateway": [["model-gateway.model.read", "builder"]],
  distribution: [
    ["distribution.channel.read", "viewer"],
    ["distribution.publication.create", "builder"],
    ["distribution.channel.write", "admin"],
  ],
  ingestion: [
    ["ingestion.sources.read", "viewer"],
    ["ingestion.sources.manage", "admin"],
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

const OPERATOR_ACTIONS: Record<string, string[]> = {
  identity: ["identity.me.read", "identity.tenant.read"],
  licensing: ["licensing.module.read", "licensing.grant.read", "licensing.grant.write"],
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
    const granted = operator
      ? (OPERATOR_ACTIONS[id] ?? [])
      : role
        ? (ACTIONS[id] ?? []).filter(([, min]) => RANK[role] >= RANK[min]).map(([action]) => action)
        : [];
    const usable = available && licensed;
    const reason = !available
      ? "not_deployed"
      : !licensed
        ? "no_grant"
        : granted.length === 0
          ? "role"
          : null;
    return { id, kind, available, licensed, actions: usable ? granted : [], reason };
  });
  return {
    tenant_id: tenantId,
    principal: { user_id: userId, role, platform_operator: operator },
    generated_at: new Date().toISOString(),
    modules,
  };
}
