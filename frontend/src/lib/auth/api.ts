import { api } from "@/lib/api/client";
import type { LoginRequest, Me } from "./types";

export const authApi = {
  me: () => api<Me>("/api/v1/me", { noRefresh: false }),
  login: (body: LoginRequest) =>
    api<Me>("/api/v1/auth/login", { method: "POST", body, noRefresh: true }),
  logout: () => api<undefined>("/api/v1/auth/logout", { method: "POST", noRefresh: true }),
  switchTenant: (tenantId: string) =>
    api<Me>("/api/v1/auth/switch-tenant", { method: "POST", body: { tenant_id: tenantId } }),
};
