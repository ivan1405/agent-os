/** Distribution API. Provisional until contracts/http/distribution/v1/openapi.yaml is published. */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api/client";
import { useTenantKey } from "@/lib/api/queryKeys";
import type { ChannelKind } from "@/features/registry/api";

export interface Publication {
  id: string;
  agent_id: string;
  agent_name: string;
  version: string;
  status: "live" | "pending_approval" | "failed";
  published_at: string;
  published_by: string;
}

export interface Channel {
  id: string;
  kind: ChannelKind;
  name: string;
  description: string;
  status: "connected" | "needs_setup" | "error";
  publications: number;
  last_published_at: string | null;
  error: string | null;
}

export interface ChannelDetail extends Channel {
  setup: { title: string; body: string; done: boolean }[];
  publications_list: Publication[];
  /** Present for the MCP channel: how clients connect to Agent OS's MCP endpoint. */
  mcp: { path: string; transport: string; auth: string; tools: string[] } | null;
}

export function useChannels() {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("distribution", "channels"),
    queryFn: ({ signal }) => api<{ items: Channel[] }>("/api/v1/channels", { signal }),
  });
}

export function useChannel(channelId: string) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("distribution", "channel", channelId),
    queryFn: ({ signal }) =>
      api<ChannelDetail>(`/api/v1/channels/${encodeURIComponent(channelId)}`, { signal }),
  });
}

export function usePublish(channelId: string) {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: { agent_id: string; version: string }) =>
      api<Publication>(`/api/v1/channels/${encodeURIComponent(channelId)}/publications`, {
        method: "POST",
        body,
      }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: key("distribution") });
      void client.invalidateQueries({ queryKey: key("governance") });
    },
  });
}
