import { api } from "@/lib/api/client";
import type { LoginRequest, Me } from "./types";

const me = () => api<Me>("/api/v1/me", { noRefresh: false });

/** Login and tenant switches set new session cookies; /me is then the source of truth. */
export const authApi = {
  me,
  login: async (body: LoginRequest) => {
    await api<unknown>("/api/v1/auth/login", { method: "POST", body, noRefresh: true });
    return me();
  },
  logout: () => api<undefined>("/api/v1/auth/logout", { method: "POST", noRefresh: true }),
  switchTenant: async (tenantId: string) => {
    await api<unknown>("/api/v1/auth/switch-tenant", {
      method: "POST",
      body: { tenant_id: tenantId },
    });
    return me();
  },
};
