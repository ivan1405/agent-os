/**
 * Registry API. Provisional shapes from the brief until contracts/http/registry/v1/openapi.yaml is
 * published; then these types are replaced by the generated ones (npm run api:generate).
 */
import { useMemo } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api/client";
import { useTenantKey } from "@/lib/api/queryKeys";
import type { registry } from "@/lib/api/generated";
import type { DecimalString, Page, PricingStatus } from "@/lib/api/types";

export type AgentSource = "native" | "external" | "partner";
export type AgentProtocol = "a2a" | "mcp" | "openapi";
export type AgentStatus = "draft" | "in_review" | "approved" | "eval_failed" | "withdrawn";
export type ChannelKind = "mcp" | "copilot" | "chatgpt" | "claude" | "teams" | "slack" | "custom";

export interface PersonRef {
  id: string;
  name: string;
  team: string;
}

export interface ChannelRef {
  id: string;
  kind: ChannelKind;
  name: string;
}

export interface AgentUsage {
  runs: number;
  /** Null when the agent is not metered (external agents report no token usage). */
  cost: DecimalString | null;
  currency: string;
  pricing_status: PricingStatus;
  rate_version: string | null;
}

export interface AgentSummary {
  id: string;
  name: string;
  description: string;
  source: AgentSource;
  protocol: AgentProtocol | null;
  status: AgentStatus;
  owner: PersonRef;
  latest_version: string | null;
  provider: string | null;
  channels: ChannelRef[];
  tags: string[];
  /** Last 30 days; null when observability/FinOps are not available. */
  usage_30d: AgentUsage | null;
  updated_at: string;
}

export interface AgentVersion {
  version: string;
  digest: string;
  status: "published" | "superseded" | "withdrawn";
  published_at: string;
  published_by: string;
  notes: string;
}

export interface ChannelApproval {
  channel: ChannelRef;
  version: string;
  approved_at: string;
  approved_by: string;
}

export interface AgentDetail extends AgentSummary {
  created_at: string;
  endpoint_url: string | null;
  card_url: string | null;
  skills: { id: string; name: string; description: string }[];
  tools: { name: string; access: "read" | "write" | "external" }[];
  versions: AgentVersion[];
  approvals: ChannelApproval[];
  draft_id: string | null;
}

export interface AgentFacets {
  counts: Record<"all" | "native" | "external" | "partner" | "mine", number>;
  teams: string[];
  channels: ChannelRef[];
  providers: string[];
}

export interface AgentCardPreview {
  name: string;
  description: string;
  url: string;
  version: string;
  provider: { organization: string; url: string | null } | null;
  protocol_version: string;
  skills: { id: string; name: string; description: string; tags: string[] }[];
  capabilities: { streaming: boolean; push_notifications: boolean };
  auth_schemes: string[];
  /** Problems a reviewer should see before registering (unsigned card, plain HTTP, ...). */
  warnings: string[];
}

export interface RegisterAgentRequest {
  name: string;
  description: string;
  team: string;
  endpoint_url: string;
  protocol: AgentProtocol;
  version: string;
  tags: string[];
  card_url?: string | null;
}

export interface AgentListParams {
  q: string;
  tab: string;
  team: string;
  status: string;
  channel: string;
  provider: string;
  sort: string;
  cursor: string | null;
}

export const STATUS_LABEL: Record<AgentStatus, string> = {
  draft: "Draft",
  in_review: "In review",
  approved: "Approved",
  eval_failed: "Eval failed",
  withdrawn: "Withdrawn",
};

export const STATUS_TONE = {
  draft: "neutral",
  in_review: "warn",
  approved: "ok",
  eval_failed: "bad",
  withdrawn: "neutral",
} as const;

export const PROTOCOL_LABEL: Record<AgentProtocol, string> = {
  a2a: "A2A",
  mcp: "MCP",
  openapi: "OpenAPI",
};

const DIRECTORY_PARAMS: AgentListParams = {
  q: "",
  tab: "all",
  team: "",
  status: "",
  channel: "",
  provider: "",
  sort: "name",
  cursor: null,
};

/** Agent names for screens whose contracts carry only agent ids (first 100 agents). */
export function useAgentDirectory(): Map<string, AgentSummary> {
  const agents = useAgents(DIRECTORY_PARAMS, 100);
  return useMemo(() => new Map((agents.data?.items ?? []).map((a) => [a.id, a])), [agents.data]);
}

export function useAgents(params: AgentListParams, limit = 15) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("registry", "agents", params, limit),
    queryFn: ({ signal }) =>
      api<Page<AgentSummary> & { total?: number }>("/api/v1/agents", {
        query: {
          q: params.q,
          source: params.tab === "all" || params.tab === "mine" ? undefined : params.tab,
          owner: params.tab === "mine" ? "me" : undefined,
          team: params.team,
          status: params.status,
          channel: params.channel,
          provider: params.provider,
          sort: params.sort,
          cursor: params.cursor,
          limit,
        },
        signal,
      }),
    placeholderData: keepPreviousData,
  });
}

export function useAgentFacets() {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("registry", "facets"),
    queryFn: ({ signal }) => api<AgentFacets>("/api/v1/agents/facets", { signal }),
  });
}

export function useAgent(agentId: string) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("registry", "agent", agentId),
    queryFn: ({ signal }) =>
      api<AgentDetail>(`/api/v1/agents/${encodeURIComponent(agentId)}`, { signal }),
  });
}

export function useRegisterAgent() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: RegisterAgentRequest) =>
      api<AgentDetail>("/api/v1/agents", { method: "POST", body }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("registry") }),
  });
}

export function useCardPreview() {
  return useMutation({
    mutationFn: (body: { url: string } | { card: unknown }) =>
      api<AgentCardPreview>("/api/v1/agents/card-preview", { method: "POST", body }),
  });
}

/** Agent names by id, for labelling usage, runs and sessions that only carry the agent id. */
export function useAgentNames(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("registry", "agent-names"),
    queryFn: ({ signal }) =>
      api<registry.components["schemas"]["AgentPage"]>("/api/v1/registry/agents", {
        query: { limit: 100 },
        signal,
      }),
    select: (page) => new Map(page.items.map((a) => [a.id, a.name])),
    staleTime: 60_000,
    enabled,
  });
}
