/** Licensing API. Provisional until contracts/http/licensing/v1/openapi.yaml is published. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api/client";
import { useTenantKey } from "@/lib/api/queryKeys";

export interface Grant {
  id: string;
  tenant_id: string;
  module_id: string;
  status: "active" | "expired" | "revoked";
  starts_at: string;
  expires_at: string | null;
  granted_by: string;
}

export interface LicensedTenant {
  id: string;
  slug: string;
  name: string;
  active_grants: number;
}

export function useLicensedTenants(enabled: boolean) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("licensing", "tenants"),
    queryFn: ({ signal }) =>
      api<{ items: LicensedTenant[] }>("/api/v1/licensing/tenants", { signal }),
    enabled,
  });
}

export function useGrants(tenantId: string | null) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("licensing", "grants", tenantId),
    queryFn: ({ signal }) =>
      api<{ items: Grant[] }>(
        `/api/v1/licensing/tenants/${encodeURIComponent(tenantId ?? "")}/grants`,
        { signal },
      ),
    enabled: Boolean(tenantId),
  });
}

export function useGrant() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { tenant_id: string; module_id: string; expires_at: string | null }) =>
      api<Grant>("/api/v1/licensing/grants", { method: "POST", body }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("licensing") }),
  });
}

export function useRevoke() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (grantId: string) =>
      api<Grant>(`/api/v1/licensing/grants/${encodeURIComponent(grantId)}/revoke`, {
        method: "POST",
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("licensing") }),
  });
}
