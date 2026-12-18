/** Tenant administration (identity). Provisional until contracts/http/identity/v1/openapi.yaml exists. */
import { useCallback } from "react";
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api/client";
import { useTenantKey } from "@/lib/api/queryKeys";
import type { Role } from "@/lib/auth/types";
import { useSession } from "@/lib/auth/session";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";

export interface Member {
  user_id: string;
  name: string;
  email: string;
  role: Role;
  joined_at: string;
  last_active_at: string | null;
}

export function useMembers(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("identity", "members"),
    queryFn: ({ signal }) =>
      api<{ items: Member[] }>("/api/v1/tenants/current/members", { signal }),
    enabled,
  });
}

/** Display names for user ids; falls back to a short id when the member list is not readable. */
export function usePeopleDirectory(): (id: string | null) => string {
  const canRead = useCan("identity.members.read");
  const members = useMembers(canRead);
  const { me } = useSession();
  return useCallback(
    (id: string | null) => {
      if (!id) return "—";
      if (id === me?.user.id) return `${me.user.name} (you)`;
      if (id.startsWith("service:")) return `Service ${id.slice(8)}`;
      return members.data?.items.find((m) => m.user_id === id)?.name ?? `Member ${id.slice(0, 8)}`;
    },
    [members.data, me],
  );
}

export function useChangeRole() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ userId, role }: { userId: string; role: Role }) =>
      api<Member>(`/api/v1/tenants/current/members/${encodeURIComponent(userId)}`, {
        method: "PATCH",
        body: { role },
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("identity", "members") }),
  });
}
