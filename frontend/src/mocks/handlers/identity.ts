import { http, HttpResponse } from "msw";
import { DEV_TENANTS, DEV_USERS } from "@/features/identity/devAccounts";
import type { identity } from "@/lib/api/generated";
import { db } from "../db";
import { authorize, errorResponse, guard, paginate, API } from "../http";
import { invalid } from "./registry";

type I = identity.components["schemas"];
const ROLES: I["RoleUpdate"]["role"][] = ["viewer", "builder", "admin"];

const GOVERNED: I["ApprovalRequirementsOut"]["required_actions"] = [
  "agent.distribute",
  "agent.execute",
  "agent.list",
];

export const identityHandlers = [
  http.get(`${API}/tenants/current/approval-requirements`, async () => {
    const ctx = await guard("identity.approvals.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json({
      tenant_id: ctx.tenantId,
      required_actions: ctx.data.requirements.required_actions,
    });
  }),
  http.put(`${API}/tenants/current/approval-requirements`, async ({ request }) => {
    const ctx = await guard("identity.approvals.manage");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as Partial<I["ApprovalRequirementsUpdate"]>;
    const actions = body.required_actions ?? [];
    if (!Array.isArray(actions) || actions.some((a) => !GOVERNED.includes(a)))
      return invalid([{ field: "required_actions", issue: "Unknown action." }]);
    const required_actions = [...new Set(actions)];
    ctx.data.requirements = { ...ctx.data.requirements, required_actions };
    return HttpResponse.json({ tenant_id: ctx.tenantId, required_actions });
  }),
  http.get(`${API}/identity/members`, async ({ request }) => {
    const ctx = await guard("identity.members.read");
    if (ctx instanceof Response) return ctx;
    const items: I["MemberOut"][] = [...ctx.data.members]
      .sort((a, b) => a.email.localeCompare(b.email))
      .map(({ user_id, email, name, role, joined_at }) => ({
        user_id,
        email,
        name,
        role,
        joined_at,
      }));
    return HttpResponse.json(paginate(items, new URL(request.url), 50));
  }),

  http.put(`${API}/identity/members/:userId`, async ({ params, request }) => {
    const ctx = await guard("identity.members.manage");
    if (ctx instanceof Response) return ctx;
    const member = ctx.data.members.find((m) => m.user_id === params.userId);
    if (!member) return errorResponse(404, "not_found", "Member not found.");
    if (params.userId === ctx.userId)
      return errorResponse(409, "conflict", "You can't change your own role.");
    const { role } = (await request.json()) as Partial<I["RoleUpdate"]>;
    if (!role || !ROLES.includes(role))
      return invalid([{ field: "role", issue: "Choose a role." }]);
    member.role = role;
    const user = DEV_USERS.find((u) => u.id === member.user_id);
    const tenant = Object.entries(db.tenants).find(([, data]) => data === ctx.data)?.[1].slug;
    const membership = user?.memberships.find((m) => m.tenant === tenant);
    if (membership) membership.role = role;
    const { user_id, email, name, joined_at } = member;
    return HttpResponse.json({ user_id, email, name, role, joined_at });
  }),

  http.get(`${API}/identity/tenants`, async ({ request }) => {
    const ctx = await authorize("identity.tenants.read");
    if (ctx instanceof Response) return ctx;
    const items: I["TenantOut"][] = DEV_TENANTS.map((t) => ({
      id: t.id,
      slug: t.slug,
      name: t.name,
      member_count: DEV_USERS.filter((u) => u.memberships.some((m) => m.tenant === t.slug)).length,
      created_at: "2026-11-01T00:00:00Z",
    }));
    return HttpResponse.json(paginate(items, new URL(request.url)));
  }),
];
