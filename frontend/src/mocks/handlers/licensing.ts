import { http, HttpResponse } from "msw";
import { DEV_TENANTS } from "@/features/identity/devAccounts";
import { CATALOG } from "../capabilities";
import { db } from "../db";
import { authorize, errorResponse, API } from "../http";

export const licensingHandlers = [
  http.get(`${API}/licensing/tenants`, async () => {
    const ctx = await authorize("licensing.grant.write");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json({
      items: DEV_TENANTS.map((t) => ({
        ...t,
        active_grants: db.grants.filter((g) => g.tenant_id === t.id && g.status === "active")
          .length,
      })),
    });
  }),
  http.get(`${API}/licensing/tenants/:tenantId/grants`, async ({ params }) => {
    const ctx = await authorize("licensing.grant.read");
    if (ctx instanceof Response) return ctx;
    const operator = ctx.tenantId === null;
    if (!operator && params.tenantId !== ctx.tenantId)
      return errorResponse(403, "forbidden", "You can only see your own tenant's licences.");
    return HttpResponse.json({ items: db.grants.filter((g) => g.tenant_id === params.tenantId) });
  }),
  http.post(`${API}/licensing/grants`, async ({ request }) => {
    const ctx = await authorize("licensing.grant.write");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as {
      tenant_id: string;
      module_id: string;
      expires_at: string | null;
    };
    const module = CATALOG.find((m) => m.id === body.module_id);
    if (!module || module.kind !== "optional")
      return errorResponse(422, "validation_failed", "Only optional modules need a licence.");
    if (body.expires_at && Date.parse(body.expires_at) <= Date.now()) {
      return errorResponse(422, "validation_failed", "Choose an expiry date in the future.", [
        { field: "expires_at", issue: "Must be in the future." },
      ]);
    }
    for (const g of db.grants)
      if (g.tenant_id === body.tenant_id && g.module_id === body.module_id && g.status === "active")
        g.status = "revoked";
    const grant = {
      id: `grant_${Math.random().toString(16).slice(2, 8)}`,
      tenant_id: body.tenant_id,
      module_id: body.module_id,
      status: "active" as const,
      starts_at: new Date().toISOString(),
      expires_at: body.expires_at,
      granted_by: "Platform Operator",
    };
    db.grants.push(grant);
    return HttpResponse.json(grant, { status: 201 });
  }),
  http.post(`${API}/licensing/grants/:id/revoke`, async ({ params }) => {
    const ctx = await authorize("licensing.grant.write");
    if (ctx instanceof Response) return ctx;
    const grant = db.grants.find((g) => g.id === params.id);
    if (!grant) return errorResponse(404, "not_found", "Grant not found.");
    grant.status = "revoked";
    return HttpResponse.json(grant);
  }),
];
