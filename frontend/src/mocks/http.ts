import { delay, HttpResponse } from "msw";
import type { ErrorCode } from "@/lib/api/types";
import { computeCapabilities } from "./capabilities";
import { db, tenantData } from "./db";
import type { TenantData } from "./data/seed";

export const API = "/api/v1";

let correlation = 0;

export function errorResponse(
  status: number,
  code: ErrorCode,
  message: string,
  details?: { field: string; issue: string }[],
) {
  correlation += 1;
  return HttpResponse.json(
    {
      error: {
        code,
        message,
        correlation_id: `mock-${correlation.toString().padStart(6, "0")}`,
        details,
      },
    },
    { status },
  );
}

export async function latency(): Promise<void> {
  if (db.latencyMs > 0) await delay(db.latencyMs);
}

export interface Ctx {
  userId: string;
  tenantId: string;
  data: TenantData;
}

export interface OperatorCtx {
  userId: string;
  tenantId: string | null;
}

/** Same checks the gateway and services make: session, deployment, licence, then action. */
export async function authorize(action: string): Promise<OperatorCtx | Response> {
  await latency();
  if (!db.session) return errorResponse(401, "unauthenticated", "Sign in to continue.");
  const moduleId = action.split(".")[0]!;
  const caps = computeCapabilities(db.session.userId, db.session.tenantId);
  const module = caps.modules.find((m) => m.id === moduleId);
  if (!module || !module.available)
    return errorResponse(503, "module_unavailable", `${moduleId} is not available.`);
  if (!module.licensed)
    return errorResponse(403, "module_not_licensed", `This tenant has no licence for ${moduleId}.`);
  if (!module.actions.includes(action))
    return errorResponse(403, "forbidden", "Your role does not allow this action.");
  return { userId: db.session.userId, tenantId: db.session.tenantId };
}

/** authorize() for tenant-scoped data. */
export async function guard(action: string): Promise<Ctx | Response> {
  const result = await authorize(action);
  if (result instanceof Response) return result;
  if (!result.tenantId) return errorResponse(403, "forbidden", "Select a tenant first.");
  return { userId: result.userId, tenantId: result.tenantId, data: tenantData(result.tenantId) };
}

/** Opaque cursor pagination over an in-memory list. */
export function paginate<T>(items: T[], url: URL, defaultLimit = 25) {
  const limit = Math.min(
    Number(url.searchParams.get("limit") ?? defaultLimit) || defaultLimit,
    200,
  );
  const cursor = url.searchParams.get("cursor");
  const offset = cursor ? Number(atob(cursor).replace("o:", "")) || 0 : 0;
  const slice = items.slice(offset, offset + limit);
  const next = offset + limit < items.length ? btoa(`o:${offset + limit}`) : null;
  return { items: slice, next_cursor: next };
}

export function freshness(partial = false, missing?: string[]) {
  const asOf = new Date(Date.now() - 3 * 60_000);
  asOf.setUTCSeconds(0, 0);
  return { as_of: asOf.toISOString(), partial, ...(missing ? { missing_sources: missing } : {}) };
}

export function matches(text: string, query: string | null): boolean {
  return !query || text.toLowerCase().includes(query.toLowerCase());
}

export function newId(prefix: string): string {
  return `${prefix}_${Math.random().toString(16).slice(2, 8)}`;
}
