export type Role = "viewer" | "builder" | "admin";

export interface TenantRef {
  id: string;
  slug: string;
  name: string;
}

export interface Membership {
  tenant: TenantRef;
  role: Role;
}

/** GET /api/v1/me. Provisional shape until contracts/http/identity/v1/openapi.yaml exists. */
export interface Me {
  user: { id: string; email: string; name: string };
  platform_operator: boolean;
  active_tenant: TenantRef | null;
  role: Role | null;
  memberships: Membership[];
}

export interface LoginRequest {
  email: string;
  password: string;
}
