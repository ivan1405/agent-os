import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { createContext, useCallback, useContext, useEffect, useMemo, type ReactNode } from "react";
import { isApiError, onUnauthenticated } from "@/lib/api/client";
import { authApi } from "./api";
import type { LoginRequest, Me, Role } from "./types";

export const SESSION_KEY = ["session", "me"] as const;

export type SessionStatus = "loading" | "anonymous" | "authenticated" | "error";

interface SessionValue {
  status: SessionStatus;
  me: Me | null;
  tenantId: string | null;
  role: Role | null;
  error: unknown;
  signIn: (body: LoginRequest) => Promise<Me>;
  signOut: () => Promise<void>;
  switchTenant: (tenantId: string) => Promise<void>;
  retry: () => void;
}

const SessionContext = createContext<SessionValue | null>(null);

export function SessionProvider({ children }: { children: ReactNode }) {
  const queryClient = useQueryClient();
  const meQuery = useQuery({
    queryKey: SESSION_KEY,
    queryFn: async () => {
      try {
        return await authApi.me();
      } catch (error) {
        if (isApiError(error, "unauthenticated")) return null;
        throw error;
      }
    },
    retry: false,
    staleTime: 5 * 60_000,
  });

  /** Drops every cached server state, then seeds the new session so nothing from before survives. */
  const resetCache = useCallback(
    (me: Me | null) => {
      void queryClient.cancelQueries();
      queryClient.clear();
      queryClient.setQueryData(SESSION_KEY, me);
    },
    [queryClient],
  );

  useEffect(() => {
    // Only an established session is dropped; while /me is loading its own query resolves to null.
    onUnauthenticated(() => {
      if (queryClient.getQueryData(SESSION_KEY)) resetCache(null);
    });
    return () => onUnauthenticated(null);
  }, [queryClient, resetCache]);

  const login = useMutation({ mutationFn: authApi.login, onSuccess: resetCache });
  const logout = useMutation({
    mutationFn: authApi.logout,
    onSuccess: () => resetCache(null),
  });
  const switching = useMutation({ mutationFn: authApi.switchTenant, onSuccess: resetCache });

  const me = meQuery.data ?? null;
  const status: SessionStatus = meQuery.isPending
    ? "loading"
    : meQuery.isError
      ? "error"
      : me
        ? "authenticated"
        : "anonymous";

  const value = useMemo<SessionValue>(
    () => ({
      status,
      me,
      tenantId: me?.tenant?.id ?? null,
      role: me?.tenant?.role ?? null,
      error: meQuery.error,
      signIn: (body) => login.mutateAsync(body),
      signOut: async () => {
        try {
          await logout.mutateAsync();
        } catch (error) {
          // Only an already-ended session counts as signed out; otherwise the cookies stay valid.
          if (!isApiError(error, "unauthenticated")) throw error;
          resetCache(null);
        }
      },
      switchTenant: async (tenantId) => {
        await switching.mutateAsync(tenantId);
      },
      retry: () => void meQuery.refetch(),
    }),
    [status, me, meQuery, login, logout, switching, resetCache],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  const value = useContext(SessionContext);
  if (!value) throw new Error("useSession must be used inside SessionProvider");
  return value;
}
