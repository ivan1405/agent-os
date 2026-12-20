/** Registry API on contracts/http/registry/v1 (generated types). */
import { useMemo } from "react";
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { Tone } from "@/components/ui/Badge";
import { useCostBreakdown, type CostGroup } from "@/features/finops/api";
import { api } from "@/lib/api/client";
import type { registry } from "@/lib/api/generated";
import { useTenantKey } from "@/lib/api/queryKeys";
import type { Page } from "@/lib/api/types";
import { useCan, useModuleState } from "@/lib/capabilities/CapabilitiesProvider";
import { useDebounced } from "@/lib/hooks/useDebounced";

type R = registry.components["schemas"];
export type Agent = R["Agent"];
export type AgentPage = R["AgentPage"];
export type SimilarAgentMatch = R["SimilarAgentOut"];
export type SimilarAgentList = R["SimilarAgentList"];
export type SimilarAgentsQuery = R["SimilarAgentsQuery"];
export type DuplicateCluster = R["DuplicateClusterOut"];
export type DuplicateClusterList = R["DuplicateClusterList"];
export type AgentKind = Agent["kind"];
export type AgentLifecycle = Agent["lifecycle"];
export type AgentProtocol = NonNullable<Agent["protocol"]>;
export type Visibility = Agent["visibility"];
export type AgentVersion = R["VersionSummary"];
export type AgentRegistration = R["AgentRegistration"];
export type CardImport = R["AgentCardImport"];
export type ImportApproval = R["ImportApproval"];

export const KIND_LABEL: Record<AgentKind, string> = {
  native: "Native",
  external: "External",
  partner: "Partner",
  assistant: "AI assistant",
};

export const PROTOCOL_LABEL: Record<AgentProtocol, string> = {
  a2a: "A2A",
  mcp: "MCP",
  rest: "REST",
};

export const LIFECYCLE_LABEL: Record<AgentLifecycle, string> = {
  draft: "Draft",
  active: "Active",
  deprecated: "Deprecated",
  retired: "Retired",
};

export const LIFECYCLE_TONE: Record<AgentLifecycle, Tone> = {
  draft: "neutral",
  active: "ok",
  deprecated: "warn",
  retired: "neutral",
};

export const VISIBILITY_LABEL: Record<Visibility, string> = {
  private: "Private",
  restricted: "Restricted",
  tenant: "Whole organization",
};

export const PROVENANCE_LABEL: Record<Agent["provenance"]["source"], string> = {
  studio: "Built in Studio",
  manual: "Registered manually",
  a2a_card: "Imported from an A2A Agent Card",
};

export interface AgentListParams {
  q: string;
  kind: string;
  owner_id: string;
  team: string;
  lifecycle: string;
  visibility: string;
  cursor: string | null;
}

function fetchAgents(params: AgentListParams, limit: number, signal: AbortSignal) {
  return api<AgentPage>("/api/v1/registry/agents", {
    query: {
      q: params.q || undefined,
      kind: params.kind || undefined,
      owner_id: params.owner_id || undefined,
      team: params.team || undefined,
      lifecycle: params.lifecycle || undefined,
      visibility: params.visibility || undefined,
      cursor: params.cursor,
      limit,
    },
    signal,
  });
}

export function useAgents(params: AgentListParams, limit = 25, enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("registry", "agents", params, limit),
    queryFn: ({ signal }) => fetchAgents(params, limit, signal),
    placeholderData: keepPreviousData,
    enabled,
  });
}

type CatalogFilters = Omit<AgentListParams, "cursor">;
export const ALL_AGENTS: CatalogFilters = {
  q: "",
  kind: "",
  owner_id: "",
  team: "",
  lifecycle: "",
  visibility: "",
};

export function useOrgAgents(filters: CatalogFilters, enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("registry", "org-agents", filters),
    queryFn: async ({ signal }): Promise<AgentPage> => {
      const items: Agent[] = [];
      let cursor: string | null = null;
      do {
        const page = await fetchAgents({ ...filters, cursor }, 100, signal);
        items.push(...page.items);
        cursor = page.next_cursor;
      } while (cursor);
      return { items, next_cursor: null };
    },
    staleTime: 30_000,
    enabled,
  });
}

export function useDuplicateClusters(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("registry", "duplicates"),
    queryFn: ({ signal }) => api<DuplicateClusterList>("/api/v1/registry/duplicates", { signal }),
    enabled,
  });
}

export function useSimilarAgents(agentId: string, enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("registry", "similar", agentId),
    queryFn: ({ signal }) =>
      api<SimilarAgentList>(`/api/v1/registry/agents/${encodeURIComponent(agentId)}/similar`, {
        signal,
      }),
    enabled: enabled && !!agentId,
  });
}

export function useCheckSimilarAgents(input: Partial<SimilarAgentsQuery>, enabled = true) {
  const key = useTenantKey();
  const name = input.name?.trim().slice(0, 120) ?? "";
  const description = input.description?.trim().slice(0, 2000) ?? "";
  const body = JSON.stringify({
    name,
    description,
    capabilities: input.capabilities
      ?.filter((item) => item.length > 0 && item.length <= 60)
      .slice(0, 50),
    tags: [...new Set(input.tags)]
      .filter((item) => /^[a-z0-9][a-z0-9-]{0,39}$/.test(item))
      .slice(0, 20),
    exclude_agent_id: input.exclude_agent_id,
    limit: input.limit,
  });
  const debounced = useDebounced(body, 300);
  const ready = enabled && (name.length >= 3 || description.length >= 10) && body === debounced;
  const query = useQuery({
    queryKey: key("registry", "check-similar", debounced),
    queryFn: ({ signal }) =>
      api<SimilarAgentList>("/api/v1/registry/agents/similar", {
        method: "POST",
        body: JSON.parse(debounced) as SimilarAgentsQuery,
        signal,
      }),
    enabled: ready,
    retry: false,
  });
  return { ...query, data: ready ? query.data : undefined };
}

function useDirectoryQuery<T>(select: (page: AgentPage) => T, enabled: boolean) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("registry", "directory"),
    queryFn: ({ signal }) =>
      api<AgentPage>("/api/v1/registry/agents", { query: { limit: 100 }, signal }),
    select,
    staleTime: 60_000,
    enabled,
  });
}

const byId = (page: AgentPage) => new Map(page.items.map((a) => [a.id, a]));
const namesById = (page: AgentPage) => new Map(page.items.map((a) => [a.id, a.name]));

/** The tenant's first 100 agents by id, for screens whose contracts carry only agent ids. */
export function useAgentDirectory(enabled = true): Map<string, Agent> {
  const directory = useDirectoryQuery(byId, enabled);
  return useMemo(() => directory.data ?? new Map<string, Agent>(), [directory.data]);
}

/** Agent names by id, for labelling usage, runs and sessions that only carry the agent id. */
export function useAgentNames(enabled = true) {
  return useDirectoryQuery(namesById, enabled);
}

/** Teams that own agents, for filters and the registration form. */
export function useAgentTeams(): string[] {
  const directory = useAgentDirectory();
  return useMemo(
    () =>
      [
        ...new Set([...directory.values()].map((a) => a.team).filter((t): t is string => !!t)),
      ].sort(),
    [directory],
  );
}

export function useAgent(agentId: string) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("registry", "agent", agentId),
    queryFn: ({ signal }) =>
      api<Agent>(`/api/v1/registry/agents/${encodeURIComponent(agentId)}`, { signal }),
  });
}

export function useAgentVersions(agentId: string | null, enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("registry", "versions", agentId),
    queryFn: ({ signal }) =>
      api<Page<AgentVersion>>(
        `/api/v1/registry/agents/${encodeURIComponent(agentId ?? "")}/versions`,
        { query: { limit: 100 }, signal },
      ),
    enabled: enabled && !!agentId,
  });
}

export function usePublishExternalVersion() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ agentId, userId }: { agentId: string; userId: string }) => {
      const path = `/api/v1/registry/agents/${encodeURIComponent(agentId)}`;
      const current = await api<Agent>(path);
      if (current.latest_version !== null) return current;
      await api(`${path}/versions`, {
        method: "POST",
        headers: { "Idempotency-Key": `marketplace-version:${userId}:${current.revision}` },
        body: {} satisfies R["ExternalVersionRequest"],
      });
      return api<Agent>(path);
    },
    onSuccess: (agent) => client.setQueryData(key("registry", "agent", agent.id), agent),
    onSettled: () => client.invalidateQueries({ queryKey: key("registry") }),
  });
}

export function useRegisterAgent() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: AgentRegistration) =>
      api<Agent>("/api/v1/registry/agents", { method: "POST", body }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("registry") }),
  });
}

export function useSetAgentVisibility() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ agent, visibility }: { agent: Agent; visibility: Visibility }) =>
      api<Agent>(`/api/v1/registry/agents/${encodeURIComponent(agent.id)}`, {
        method: "PATCH",
        headers: { "If-Match": `"${agent.revision}"` },
        body: { visibility } satisfies R["AgentUpdate"],
      }),
    onSuccess: (agent) => client.setQueryData(key("registry", "agent", agent.id), agent),
    onSettled: () => client.invalidateQueries({ queryKey: key("registry") }),
  });
}

export function useImports(status: CardImport["status"] | null, enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("registry", "imports", status),
    queryFn: ({ signal }) =>
      api<Page<CardImport>>("/api/v1/registry/imports", {
        query: { status: status ?? undefined, limit: 50 },
        signal,
      }),
    enabled,
  });
}

export function useImport(importId: string | null) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("registry", "import", importId),
    queryFn: ({ signal }) =>
      api<CardImport>(`/api/v1/registry/imports/${encodeURIComponent(importId ?? "")}`, { signal }),
    enabled: !!importId,
  });
}

export function useImportCard() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      return api<CardImport>("/api/v1/registry/imports/a2a", { method: "POST", body: form });
    },
    onSuccess: () => client.invalidateQueries({ queryKey: key("registry", "imports") }),
  });
}

export function useDecideImport() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (
      decision:
        { id: string; approve: true; body: ImportApproval } | { id: string; approve: false },
    ): Promise<{ import: CardImport; agent: Agent } | CardImport> =>
      decision.approve
        ? api<{ import: CardImport; agent: Agent }>(
            `/api/v1/registry/imports/${encodeURIComponent(decision.id)}/approve`,
            { method: "POST", body: decision.body },
          )
        : api<CardImport>(`/api/v1/registry/imports/${encodeURIComponent(decision.id)}/reject`, {
            method: "POST",
          }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("registry") }),
  });
}

const LAST_30_DAYS = {
  range: "30d",
  agent: "",
  source: "",
  provider: "",
  model: "",
  group: "agent",
} as const;

/** Cost over the last 30 days per agent id, when FinOps is licensed and readable. */
export function useAgentCosts(agentId?: string) {
  const enabledModule = useModuleState("finops") === "available";
  const enabledAllowed = useCan("finops.cost.read");
  const enabled = enabledModule && enabledAllowed;
  const breakdown = useCostBreakdown({ ...LAST_30_DAYS, agent: agentId ?? "" }, "agent", enabled);
  const costs = useMemo(
    () => new Map<string, CostGroup>((breakdown.data?.items ?? []).map((g) => [g.key, g])),
    [breakdown.data],
  );
  return { enabled, costs, query: breakdown };
}
