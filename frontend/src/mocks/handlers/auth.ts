import { http, HttpResponse } from "msw";
import { DEV_TENANTS, DEV_USERS } from "@/features/identity/devAccounts";
import type { Me } from "@/lib/auth/types";
import { computeCapabilities } from "../capabilities";
import { DEV_PASSWORD } from "../data/accounts";
import { db } from "../db";
import { API, errorResponse, latency } from "../http";

function tenantRef(slug: string) {
  const t = DEV_TENANTS.find((x) => x.slug === slug)!;
  return { id: t.id, slug: t.slug, name: t.name };
}

export function meFor(userId: string, tenantId: string | null): Me {
  const user = DEV_USERS.find((u) => u.id === userId)!;
  const memberships = user.memberships.map((m) => ({ ...tenantRef(m.tenant), role: m.role }));
  return {
    user: {
      id: user.id,
      email: user.email,
      name: user.name,
      platform_operator: Boolean(user.platform_operator),
    },
    tenant: memberships.find((m) => m.id === tenantId) ?? null,
    memberships,
    session: { id: "mock-session", expires_at: new Date(Date.now() + 8 * 3_600_000).toISOString() },
  };
}

export const authHandlers = [
  http.post(`${API}/auth/login`, async ({ request }) => {
    await latency();
    const body = (await request.json().catch(() => ({}))) as { email?: string; password?: string };
    const user = DEV_USERS.find((u) => u.email.toLowerCase() === body.email?.trim().toLowerCase());
    if (!user || body.password !== DEV_PASSWORD) {
      return errorResponse(401, "unauthenticated", "The email or password is not correct.");
    }
    const first = user.memberships[0];
    db.session = { userId: user.id, tenantId: first ? tenantRef(first.tenant).id : null };
    return HttpResponse.json(meFor(user.id, db.session.tenantId));
  }),
  http.post(`${API}/auth/refresh`, async () => {
    await latency();
    return db.session
      ? new HttpResponse(null, { status: 204 })
      : errorResponse(401, "unauthenticated", "Session expired.");
  }),
  http.post(`${API}/auth/logout`, async () => {
    db.session = null;
    return new HttpResponse(null, { status: 204 });
  }),
  http.post(`${API}/auth/switch-tenant`, async ({ request }) => {
    await latency();
    if (!db.session) return errorResponse(401, "unauthenticated", "Sign in to continue.");
    const { tenant_id } = (await request.json()) as { tenant_id: string };
    const me = meFor(db.session.userId, tenant_id);
    if (!me.tenant)
      return errorResponse(403, "forbidden", "You are not a member of that tenant.");
    db.session = { ...db.session, tenantId: tenant_id };
    return HttpResponse.json(me);
  }),
  http.get(`${API}/me`, async () => {
    await latency();
    if (!db.session) return errorResponse(401, "unauthenticated", "Sign in to continue.");
    return HttpResponse.json(meFor(db.session.userId, db.session.tenantId));
  }),
  http.get(`${API}/me/capabilities`, async () => {
    await latency();
    if (!db.session) return errorResponse(401, "unauthenticated", "Sign in to continue.");
    return HttpResponse.json(computeCapabilities(db.session.userId, db.session.tenantId));
  }),
];
