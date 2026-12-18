/** Marketplace API. Provisional until contracts/http/marketplace/v1/openapi.yaml is published. */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api/client";
import { useTenantKey } from "@/lib/api/queryKeys";
import type { Page } from "@/lib/api/types";
import type { AgentSource, ChannelRef } from "@/features/registry/api";

export interface Listing {
  id: string;
  agent_id: string;
  name: string;
  summary: string;
  publisher: string;
  category: string;
  version: string;
  source: AgentSource;
  installs: number;
  installed: boolean;
  verified: boolean;
  channels: ChannelRef[];
  updated_at: string;
}

export function useListings(params: { q: string; category: string; cursor: string | null }) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("marketplace", "listings", params),
    queryFn: ({ signal }) =>
      api<Page<Listing>>("/api/v1/marketplace/listings", {
        query: { ...params, limit: 12 },
        signal,
      }),
    placeholderData: keepPreviousData,
  });
}

export function useCategories() {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("marketplace", "categories"),
    queryFn: ({ signal }) => api<{ items: string[] }>("/api/v1/marketplace/categories", { signal }),
  });
}

export function useInstallListing() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (listingId: string) =>
      api<Listing>(`/api/v1/marketplace/listings/${encodeURIComponent(listingId)}/install`, {
        method: "POST",
      }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: key("marketplace") });
      void client.invalidateQueries({ queryKey: key("registry") });
    },
  });
}
