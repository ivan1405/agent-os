import { useQuery, type UseQueryResult } from "@tanstack/react-query";
import { createContext, useContext, type ReactNode } from "react";
import { api } from "@/lib/api/client";
import { tenantKey } from "@/lib/api/queryKeys";
import { useSession } from "@/lib/auth/session";
import { canPerform, moduleState } from "./state";
import type { Capabilities, ModuleState } from "./types";

/** Licence and deployment changes appear on the next refresh without rebuilding the frontend. */
export const CAPABILITIES_REFRESH_MS = 60_000;

const CapabilitiesContext = createContext<UseQueryResult<Capabilities> | null>(null);

export function CapabilitiesProvider({ children }: { children: ReactNode }) {
  const { tenantId, status } = useSession();
  const query = useQuery({
    queryKey: tenantKey(tenantId ?? "platform", "capabilities"),
    queryFn: () => api<Capabilities>("/api/v1/me/capabilities"),
    enabled: status === "authenticated",
    refetchInterval: CAPABILITIES_REFRESH_MS,
    refetchOnWindowFocus: true,
    staleTime: 15_000,
  });
  return <CapabilitiesContext.Provider value={query}>{children}</CapabilitiesContext.Provider>;
}

export function useCapabilitiesQuery(): UseQueryResult<Capabilities> {
  const value = useContext(CapabilitiesContext);
  if (!value) throw new Error("useCapabilitiesQuery must be used inside CapabilitiesProvider");
  return value;
}

export function useModuleState(moduleId: string): ModuleState {
  return moduleState(useCapabilitiesQuery().data, moduleId);
}

/** Gates a control. Hiding a button never replaces backend enforcement. */
export function useCan(action: string): boolean {
  return canPerform(useCapabilitiesQuery().data, action);
}
