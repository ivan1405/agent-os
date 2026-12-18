/** Tenant administration on contracts/http/identity/v1 (generated types). */
import { useCallback } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api/client";
import type { identity } from "@/lib/api/generated";
import { useTenantKey } from "@/lib/api/queryKeys";
import { useSession } from "@/lib/auth/session";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";

type I = identity.components["schemas"];
export type Member = I["MemberOut"];
export type MemberRole = Member["role"];
export type Tenant = I["TenantOut"];
export type ApprovalRequirements = I["ApprovalRequirementsOut"];
export type RequiredAction = ApprovalRequirements["required_actions"][number];

export function useMembers(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("identity", "members"),
    queryFn: ({ signal }) =>
      api<I["MemberPage"]>("/api/v1/identity/members", { query: { limit: 100 }, signal }),
    enabled,
  });
}

/** Display names for user ids (plain or `user:`-prefixed); a short id when members aren't readable. */
export function usePeopleDirectory(): (id: string | null | undefined) => string {
  const canRead = useCan("identity.members.read");
  const members = useMembers(canRead);
  const { me } = useSession();
  return useCallback(
    (raw: string | null | undefined) => {
      if (!raw) return "—";
      if (raw.startsWith("service:")) return `Service ${raw.slice(8)}`;
      const id = raw.startsWith("user:") ? raw.slice(5) : raw;
      if (id === me?.user.id) return `${me.user.name} (you)`;
      return members.data?.items.find((m) => m.user_id === id)?.name ?? `Member ${id.slice(0, 8)}`;
    },
    [members.data, me],
  );
}

export function useChangeRole() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ userId, role }: { userId: string; role: MemberRole }) =>
      api<Member>(`/api/v1/identity/members/${encodeURIComponent(userId)}`, {
        method: "PUT",
        body: { role },
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("identity", "members") }),
  });
}

/** Every tenant on the platform (platform operators only). */
export function useTenants(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("identity", "tenants"),
    queryFn: ({ signal }) =>
      api<I["TenantPage"]>("/api/v1/identity/tenants", { query: { limit: 100 }, signal }),
    enabled,
  });
}

/** Core's per-tenant switch for which actions need a governance approval. */
export function useApprovalRequirements(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("identity", "approval-requirements"),
    queryFn: ({ signal }) =>
      api<ApprovalRequirements>("/api/v1/tenants/current/approval-requirements", { signal }),
    enabled,
  });
}

export function useSetApprovalRequirements() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (required_actions: RequiredAction[]) =>
      api<ApprovalRequirements>("/api/v1/tenants/current/approval-requirements", {
        method: "PUT",
        body: { required_actions },
      }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: key("identity") });
      void client.invalidateQueries({ queryKey: key("governance") });
    },
  });
}
