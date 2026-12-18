import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { Tooltip } from "radix-ui";
import type { ReactNode } from "react";
import { ToastProvider } from "@/components/ui/Toast";
import { ApiError } from "@/lib/api/client";
import { SessionProvider } from "@/lib/auth/session";
import { CapabilitiesProvider } from "@/lib/capabilities/CapabilitiesProvider";
import { ThemeProvider } from "@/styles/ThemeProvider";
import type { ThemeId } from "@/styles/themes";

const NO_RETRY = new Set([
  "unauthenticated",
  "forbidden",
  "module_not_licensed",
  "not_found",
  "validation_failed",
  "bad_request",
  "network_error",
]);

export function createQueryClient(): QueryClient {
  return new QueryClient({
    defaultOptions: {
      queries: {
        staleTime: 30_000,
        refetchOnWindowFocus: false,
        retry: (count, error) =>
          !(error instanceof ApiError && NO_RETRY.has(error.code)) && count < 2,
      },
      mutations: { retry: false },
    },
  });
}

export function AppProviders({
  client,
  theme,
  children,
}: {
  client: QueryClient;
  theme?: ThemeId;
  children: ReactNode;
}) {
  return (
    <ThemeProvider initial={theme}>
      <QueryClientProvider client={client}>
        <SessionProvider>
          <CapabilitiesProvider>
            <Tooltip.Provider delayDuration={300}>
              <ToastProvider>{children}</ToastProvider>
            </Tooltip.Provider>
          </CapabilitiesProvider>
        </SessionProvider>
      </QueryClientProvider>
    </ThemeProvider>
  );
}
