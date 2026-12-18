import { http, HttpResponse } from "msw";
import { DEV_TENANTS } from "@/features/identity/devAccounts";
import type { licensing } from "@/lib/api/generated";
import { moduleName } from "@/lib/capabilities/modules";
import { OPERATOR_ACTOR, OPTIONAL_MODULES, type MockGrant } from "../data/licensing";
import { db } from "../db";
import { authorize, errorResponse, guard, paginate, API } from "../http";
import { invalid } from "./registry";

type L = licensing.components["schemas"];
const now = () => new Date().toISOString();

const MODULES: L["ModuleOut"][] = OPTIONAL_MODULES.map((id) => ({
  id,
  name: moduleName(id),
  entitlement: id,
  description: `Optional module: ${moduleName(id)}.`,
}));

const TRANSITIONS: Record<string, { from: MockGrant["status"][]; to: MockGrant["status"] }> = {
  suspend: { from: ["active"], to: "suspended" },
  revoke: { from: ["active", "suspended", "expired"], to: "revoked" },
  reactivate: { from: ["suspended", "revoked", "expired"], to: "active" },
};

const audit: L["AuditOut"][] = [];

const PAST_TENSE = {
  suspend: "suspended",
  revoke: "revoked",
  reactivate: "reactivated",
} as const;

function record(grant: MockGrant, action: string, from: string | null, reason: string | null) {
  audit.unshift({
    id: crypto.randomUUID(),
    action,
    actor: OPERATOR_ACTOR,
    details: {},
    entitlement: grant.entitlement,
    from_status: from,
    to_status: grant.status,
    grant_id: grant.id,
    plan_id: grant.plan_id,
    reason,
    tenant_id: grant.tenant_id,
    occurred_at: now(),
  });
}

export const licensingHandlers = [
  http.get(`${API}/licensing/audit`, async ({ request }) => {
    const ctx = await authorize("licensing.audit.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const tenantId = url.searchParams.get("tenant_id");
    return HttpResponse.json(
      paginate(
        audit.filter((a) => !tenantId || a.tenant_id === tenantId),
        url,
        20,
      ),
    );
  }),

  http.get(`${API}/licensing/tenant`, async () => {
    const ctx = await guard("licensing.tenant.read");
    if (ctx instanceof Response) return ctx;
    const modules: L["TenantModuleOut"][] = OPTIONAL_MODULES.flatMap((entitlement) => {
      const grants = db.grants.filter(
        (g) => g.tenant_id === ctx.tenantId && g.entitlement === entitlement,
      );
      const grant = grants.find((g) => g.status === "active") ?? grants.at(-1);
      return grant
        ? [
            {
              entitlement,
              name: moduleName(entitlement),
              status: grant.status,
              valid_from: grant.valid_from,
              valid_until: grant.valid_until,
              limits: grant.limits,
              plan: null,
            },
          ]
        : [];
    });
    return HttpResponse.json({ tenant_id: ctx.tenantId, modules });
  }),

  http.get(`${API}/licensing/modules`, async () => {
    const ctx = await authorize("licensing.grants.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json(MODULES);
  }),

  http.get(`${API}/licensing/plans`, async () => {
    const ctx = await authorize("licensing.grants.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json([]);
  }),

  http.get(`${API}/licensing/grants`, async ({ request }) => {
    const ctx = await authorize("licensing.grants.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const tenantId = url.searchParams.get("tenant_id");
    const items = db.grants
      .filter((g) => !tenantId || g.tenant_id === tenantId)
      .sort(
        (a, b) =>
          a.entitlement.localeCompare(b.entitlement) || b.created_at.localeCompare(a.created_at),
      );
    return HttpResponse.json(paginate(items, url, 50));
  }),

  http.post(`${API}/licensing/grants`, async ({ request }) => {
    const ctx = await authorize("licensing.grants.manage");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as Partial<L["GrantCreate"]>;
    const problems: { field: string; issue: string }[] = [];
    if (!DEV_TENANTS.some((t) => t.id === body.tenant_id))
      problems.push({ field: "tenant_id", issue: "Unknown tenant." });
    if (!body.module || !OPTIONAL_MODULES.includes(body.module))
      problems.push({ field: "module", issue: "Choose an optional module." });
    if (body.valid_until && body.valid_from && body.valid_until <= body.valid_from)
      problems.push({ field: "valid_until", issue: "Must be after the start date." });
    if (problems.length) return invalid(problems);
    if (
      db.grants.some(
        (g) =>
          g.tenant_id === body.tenant_id && g.entitlement === body.module && g.status === "active",
      )
    )
      return errorResponse(
        409,
        "conflict",
        "This tenant already has an active grant for that module.",
      );
    const at = now();
    const grant: MockGrant = {
      id: crypto.randomUUID(),
      tenant_id: body.tenant_id!,
      entitlement: body.module!,
      plan_id: null,
      status: "active",
      valid_from: body.valid_from ?? null,
      valid_until: body.valid_until ?? null,
      limits: {},
      reason: body.reason ?? null,
      created_at: at,
      updated_at: at,
      created_by: OPERATOR_ACTOR,
      updated_by: OPERATOR_ACTOR,
    };
    db.grants.push(grant);
    record(grant, "granted", null, grant.reason);
    return HttpResponse.json(grant, { status: 201 });
  }),

  http.get(`${API}/licensing/grants/:id`, async ({ params }) => {
    const ctx = await authorize("licensing.grants.read");
    if (ctx instanceof Response) return ctx;
    const grant = db.grants.find((g) => g.id === params.id);
    if (!grant) return errorResponse(404, "not_found", "Grant not found.");
    return HttpResponse.json(grant);
  }),

  ...Object.entries(TRANSITIONS).map(([action, rule]) =>
    http.post(`${API}/licensing/grants/:id/${action}`, async ({ params, request }) => {
      const ctx = await authorize("licensing.grants.manage");
      if (ctx instanceof Response) return ctx;
      const grant = db.grants.find((g) => g.id === params.id);
      if (!grant) return errorResponse(404, "not_found", "Grant not found.");
      if (!rule.from.includes(grant.status))
        return errorResponse(409, "conflict", `A ${grant.status} grant can't be changed that way.`);
      const body = (await request.json().catch(() => ({}))) as L["Reactivation"];
      const from = grant.status;
      Object.assign(grant, {
        status: rule.to,
        reason: body.reason ?? grant.reason,
        ...(action === "reactivate" && body.valid_until !== undefined
          ? { valid_until: body.valid_until }
          : {}),
        updated_at: now(),
        updated_by: OPERATOR_ACTOR,
      });
      record(grant, PAST_TENSE[action as keyof typeof PAST_TENSE], from, body.reason ?? null);
      return HttpResponse.json(grant);
    }),
  ),
];
