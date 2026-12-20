/** Marketplace API on contracts/http/marketplace/v1 (generated types). */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api/client";
import type { marketplace } from "@/lib/api/generated";
import { useTenantKey } from "@/lib/api/queryKeys";

type M = marketplace.components["schemas"];
export type Listing = M["Listing"];
export type ListingDetail = M["ListingDetail"];
export type ListableAgent = M["ListableAgent"];
export type Category = M["Category"];
export type LaunchHandoff = M["LaunchHandoff"];
export type PublishListingRequest = M["PublishListingRequest"];

export const CATEGORY_LABEL: Record<Category, string> = {
  productivity: "Productivity",
  finance: "Finance",
  engineering: "Engineering",
  sales: "Sales",
  support: "Support",
  legal: "Legal",
  operations: "Operations",
  data: "Data",
  other: "Other",
};

export interface ListingFilters {
  q: string;
  category: string;
  kind: string;
  cursor: string | null;
}

export function useListings(params: ListingFilters) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("marketplace", "listings", params),
    queryFn: ({ signal }) =>
      api<M["ListingPage"]>("/api/v1/marketplace/listings", {
        query: {
          q: params.q || undefined,
          category: params.category || undefined,
          kind: params.kind || undefined,
          cursor: params.cursor ?? undefined,
          limit: 12,
        },
        signal,
      }),
    placeholderData: keepPreviousData,
  });
}

/** Agents the caller may list, with their current listing if any. */
export function useListableAgents(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("marketplace", "listable"),
    queryFn: ({ signal }) =>
      api<M["ListableAgentPage"]>("/api/v1/marketplace/agents", { query: { limit: 100 }, signal }),
    enabled,
  });
}

export function useAgentListing(agentId: string) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("marketplace", "agent-listing", agentId),
    queryFn: async ({ signal }): Promise<ListableAgent["listing"]> => {
      let cursor: string | null = null;
      do {
        const page: M["ListableAgentPage"] = await api("/api/v1/marketplace/agents", {
          query: { cursor, limit: 100 },
          signal,
        });
        const agent = page.items.find((item) => item.id === agentId);
        if (agent) return agent.listing;
        cursor = page.next_cursor;
      } while (cursor);
      return null;
    },
  });
}

function useMarketplaceMutation<TVars, TResult>(fn: (vars: TVars) => Promise<TResult>) {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => client.invalidateQueries({ queryKey: key("marketplace") }),
  });
}

export function usePublishListing() {
  return useMarketplaceMutation((body: PublishListingRequest) =>
    api<ListingDetail>("/api/v1/marketplace/listings", { method: "POST", body }),
  );
}

export function useWithdrawListing() {
  return useMarketplaceMutation((listingId: string) =>
    api<ListingDetail>(`/api/v1/marketplace/listings/${encodeURIComponent(listingId)}/withdraw`, {
      method: "POST",
    }),
  );
}

export function useLaunchListing() {
  return useMutation({
    mutationFn: ({ listingId, version }: { listingId: string; version?: number | null }) =>
      api<LaunchHandoff>(`/api/v1/marketplace/listings/${encodeURIComponent(listingId)}/launch`, {
        method: "POST",
        body: version ? { version } : {},
      }),
  });
}
