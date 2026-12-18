/** Licensing API on contracts/http/licensing/v1 (generated types). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { Tone } from "@/components/ui/Badge";
import { api } from "@/lib/api/client";
import type { licensing } from "@/lib/api/generated";
import { useTenantKey } from "@/lib/api/queryKeys";

type L = licensing.components["schemas"];
export type TenantLicense = L["TenantLicenseOut"];
export type TenantModule = L["TenantModuleOut"];
export type LicensableModule = L["ModuleOut"];
export type Plan = L["PlanOut"];
export type Grant = L["GrantOut"];
export type GrantCreate = L["GrantCreate"];
export type GrantStatus = Grant["status"];
export type AuditEntry = L["AuditOut"];
export type GrantAction = "suspend" | "revoke" | "reactivate";

export const GRANT_STATUS_LABEL: Record<GrantStatus, string> = {
  active: "Active",
  none: "Not licensed",
  expired: "Expired",
  suspended: "Suspended",
  revoked: "Revoked",
};

export const GRANT_STATUS_TONE: Record<GrantStatus, Tone> = {
  active: "ok",
  none: "neutral",
  expired: "warn",
  suspended: "warn",
  revoked: "bad",
};

/** The caller's tenant: every optional module with its licence state. */
export function useTenantLicense(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("licensing", "tenant"),
    queryFn: ({ signal }) => api<TenantLicense>("/api/v1/licensing/tenant", { signal }),
    enabled,
  });
}

export function useLicensableModules(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("licensing", "modules"),
    queryFn: ({ signal }) => api<LicensableModule[]>("/api/v1/licensing/modules", { signal }),
    staleTime: 5 * 60_000,
    enabled,
  });
}

export function usePlans(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("licensing", "plans"),
    queryFn: ({ signal }) => api<Plan[]>("/api/v1/licensing/plans", { signal }),
    enabled,
  });
}

export function useGrants(tenantId: string | null) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("licensing", "grants", tenantId),
    queryFn: ({ signal }) =>
      api<L["GrantPage"]>("/api/v1/licensing/grants", {
        query: { tenant_id: tenantId ?? undefined, limit: 100 },
        signal,
      }),
    enabled: Boolean(tenantId),
  });
}

export function useLicensingAudit(tenantId: string | null) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("licensing", "audit", tenantId),
    queryFn: ({ signal }) =>
      api<L["AuditPage"]>("/api/v1/licensing/audit", {
        query: { tenant_id: tenantId ?? undefined, limit: 20 },
        signal,
      }),
    enabled: Boolean(tenantId),
  });
}

export function useCreateGrant() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: GrantCreate) =>
      api<Grant>("/api/v1/licensing/grants", { method: "POST", body }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("licensing") }),
  });
}

export function useGrantAction() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({
      grantId,
      action,
      reason,
      validUntil,
    }: {
      grantId: string;
      action: GrantAction;
      reason: string;
      validUntil?: string | null;
    }) =>
      api<Grant>(`/api/v1/licensing/grants/${encodeURIComponent(grantId)}/${action}`, {
        method: "POST",
        body:
          action === "reactivate"
            ? { reason: reason || null, valid_until: validUntil ?? null }
            : { reason: reason || null },
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("licensing") }),
  });
}
