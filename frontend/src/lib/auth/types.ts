import type { identity } from "@/lib/api/generated";

type I = identity.components["schemas"];

/** A tenant the user belongs to, with their role in it. */
export type TenantRef = I["TenantRef"];
export type Role = TenantRef["role"];

/** GET /api/v1/me: the user, the active tenant (null for a platform operator) and all memberships. */
export type Me = I["MeOut"];

export interface LoginRequest {
  email: string;
  password: string;
}
