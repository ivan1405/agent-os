import { useQueries, useQuery } from "@tanstack/react-query";
import {
  type CostBreakdown,
  type CostDimension,
  type CostSummary,
  usageWindow,
} from "@/features/finops/api";
import type { Listing } from "@/features/marketplace/api";
import type { Agent } from "@/features/registry/api";
import { api } from "@/lib/api/client";
import { useTenantKey } from "@/lib/api/queryKeys";
import type { Page } from "@/lib/api/types";

type Window = ReturnType<typeof usageWindow>;

export function useOverviewSpend(range: string, enabled: boolean) {
  const key = useTenantKey();
  const window = usageWindow(range);
  const previous = usageWindow(range, Date.parse(window.from) - 1);
  const summary = (query: Window) => ({
    queryKey: key("finops", "summary", query),
    queryFn: ({ signal }: { signal: AbortSignal }) =>
      api<CostSummary>("/api/v1/finops/summary", { query, signal }),
    enabled,
  });
  const breakdown = (dimension: CostDimension, assistantsOnly?: boolean) => {
    const query = { ...window, dimension, assistants_only: assistantsOnly ?? null };
    return {
      queryKey: key("finops", "breakdown", query),
      queryFn: ({ signal }: { signal: AbortSignal }) =>
        api<CostBreakdown>("/api/v1/finops/breakdown", { query, signal }),
      enabled,
    };
  };
  const [current, prior, daily, teams, agents, models, assistants] = useQueries({
    queries: [
      summary(window),
      summary(previous),
      breakdown("date"),
      breakdown("team"),
      breakdown("agent"),
      breakdown("model"),
      breakdown("source", true),
    ],
  });
  return { window, current, prior, daily, teams, agents, models, assistants };
}

async function listAll<T extends { id: string }>(path: string, signal: AbortSignal): Promise<T[]> {
  const items = new Map<string, T>();
  let cursor: string | null = null;
  do {
    const page: Page<T> = await api<Page<T>>(path, { query: { limit: 100, cursor }, signal });
    for (const item of page.items) items.set(item.id, item);
    cursor = page.next_cursor;
  } while (cursor);
  return [...items.values()];
}

export function useOverviewCatalog(enabled: boolean) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("registry", "overview-catalog"),
    queryFn: async ({ signal }) => {
      const agents = await listAll<Agent>("/api/v1/registry/agents", signal);
      return agents.sort((a, b) => Date.parse(b.created_at) - Date.parse(a.created_at));
    },
    enabled,
    staleTime: 30_000,
  });
}

export function useOverviewShares(enabled: boolean) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("marketplace", "overview-shares"),
    queryFn: async ({ signal }) => {
      const listings = await listAll<Listing>("/api/v1/marketplace/listings", signal);
      return listings
        .filter((l) => l.status === "published")
        .sort((a, b) => Date.parse(b.published_at ?? "") - Date.parse(a.published_at ?? ""))
        .slice(0, 4);
    },
    enabled,
    staleTime: 30_000,
  });
}
