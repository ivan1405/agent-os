/** Distribution API on contracts/http/distribution/v1 (generated types). */
import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { Tone } from "@/components/ui/Badge";
import { api } from "@/lib/api/client";
import type { distribution } from "@/lib/api/generated";
import { useTenantKey } from "@/lib/api/queryKeys";
import type { Page } from "@/lib/api/types";

type D = distribution.components["schemas"];
export type Channel = D["ChannelOut"];
export type ChannelDetail = D["ChannelDetailOut"];
export type ChannelType = Channel["type"];
export type ChannelProfile = D["ChannelTypeOut"];
export type ChannelCreate = D["ChannelCreate"];
export type ChannelUpdate = D["ChannelUpdate"];
export type ChannelState = Channel["state"];
export type SetupStatus = Channel["setup_status"];
export type Evidence = D["EvidenceOut"];
export type EvidenceResult = D["ChannelEvidenceOut"];
export type Endpoint = D["EndpointOut"];
export type Credential = D["CredentialOut"];
export type IssuedCredential = D["IssuedCredentialOut"];
export type CredentialCreate = D["CredentialCreate"];

export const CHANNEL_TYPE_LABEL: Record<ChannelType, string> = {
  chatgpt: "ChatGPT",
  claude: "Claude",
  copilot: "Microsoft 365 Copilot",
  mcp: "MCP client",
};

export const SETUP_STEPS: SetupStatus[] = [
  "configured",
  "locally_verified",
  "externally_verified",
  "published",
];

export const SETUP_LABEL: Record<SetupStatus, string> = {
  configured: "Configured",
  locally_verified: "Verified locally",
  externally_verified: "Verified externally",
  published: "Published",
};

export const SETUP_TONE: Record<SetupStatus, Tone> = {
  configured: "neutral",
  locally_verified: "accent",
  externally_verified: "accent",
  published: "ok",
};

export const STATE_LABEL: Record<ChannelState, string> = {
  active: "Active",
  disabled: "Disabled",
  revoked: "Revoked",
};

export const STATE_TONE: Record<ChannelState, Tone> = {
  active: "ok",
  disabled: "warn",
  revoked: "bad",
};

export const EVIDENCE_LABEL: Record<Evidence["kind"], string> = {
  local_connection_test: "Local connection test",
  external_connection_test: "External connection test",
  publication_record: "Publication record",
};

export function useChannelTypes() {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("distribution", "channel-types"),
    queryFn: ({ signal }) =>
      api<ChannelProfile[]>("/api/v1/distribution/channel-types", { signal }),
    staleTime: 5 * 60_000,
  });
}

export function useEndpoint() {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("distribution", "endpoint"),
    queryFn: ({ signal }) => api<Endpoint>("/api/v1/distribution/endpoint", { signal }),
    staleTime: 5 * 60_000,
  });
}

export function useChannels(agentId?: string) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("distribution", "channels", agentId ?? null),
    queryFn: ({ signal }) =>
      api<Page<Channel>>("/api/v1/distribution/channels", {
        query: { agent_id: agentId || undefined, limit: 100 },
        signal,
      }),
  });
}

export function useChannel(channelId: string) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("distribution", "channel", channelId),
    queryFn: ({ signal }) =>
      api<ChannelDetail>(`/api/v1/distribution/channels/${encodeURIComponent(channelId)}`, {
        signal,
      }),
  });
}

function useDistributionMutation<TVars, TResult>(fn: (vars: TVars) => Promise<TResult>) {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: fn,
    onSuccess: () => client.invalidateQueries({ queryKey: key("distribution") }),
  });
}

const channelPath = (id: string, action = "") =>
  `/api/v1/distribution/channels/${encodeURIComponent(id)}${action ? `/${action}` : ""}`;

export function useCreateChannel() {
  return useDistributionMutation((body: ChannelCreate) =>
    api<Channel>("/api/v1/distribution/channels", { method: "POST", body }),
  );
}

export function useUpdateChannel(channelId: string) {
  return useDistributionMutation((body: ChannelUpdate) =>
    api<Channel>(channelPath(channelId), { method: "PATCH", body }),
  );
}

export function useTestChannel(channelId: string) {
  return useDistributionMutation((target: "local" | "external") =>
    api<EvidenceResult>(channelPath(channelId, "tests"), { method: "POST", body: { target } }),
  );
}

export function useRecordPublication(channelId: string) {
  return useDistributionMutation((reference_url: string) =>
    api<EvidenceResult>(channelPath(channelId, "publication"), {
      method: "POST",
      body: { reference_url },
    }),
  );
}

export function useChannelState(channelId: string) {
  return useDistributionMutation((action: "disable" | "enable" | "revoke") =>
    api<Channel>(channelPath(channelId, action), { method: "POST" }),
  );
}

export function useCredentials(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("distribution", "credentials"),
    queryFn: ({ signal }) =>
      api<Page<Credential>>("/api/v1/distribution/credentials", { query: { limit: 100 }, signal }),
    enabled,
  });
}

export function useIssueCredential() {
  return useDistributionMutation((body: CredentialCreate) =>
    api<IssuedCredential>("/api/v1/distribution/credentials", { method: "POST", body }),
  );
}

export function useRevokeCredential() {
  return useDistributionMutation((credentialId: string) =>
    api<Credential>(`/api/v1/distribution/credentials/${encodeURIComponent(credentialId)}/revoke`, {
      method: "POST",
    }),
  );
}
