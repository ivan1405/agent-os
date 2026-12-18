import { http, HttpResponse } from "msw";
import type { Role } from "@/lib/auth/types";
import { errorResponse, guard, API } from "../http";

export const identityHandlers = [
  http.get(`${API}/tenants/current/members`, async () => {
    const ctx = await guard("identity.members.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json({ items: ctx.data.members });
  }),
  http.patch(`${API}/tenants/current/members/:userId`, async ({ params, request }) => {
    const ctx = await guard("identity.members.manage");
    if (ctx instanceof Response) return ctx;
    if (params.userId === ctx.userId)
      return errorResponse(412, "precondition_failed", "You can't change your own role.");
    const member = ctx.data.members.find((m) => m.user_id === params.userId);
    if (!member) return errorResponse(404, "not_found", "Member not found.");
    const { role } = (await request.json()) as { role: Role };
    member.role = role;
    return HttpResponse.json(member);
  }),
];
