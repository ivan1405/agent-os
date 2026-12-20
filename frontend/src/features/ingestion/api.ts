/** Ingestion API, typed from contracts/http/ingestion/v1/openapi.yaml. */
import {
  keepPreviousData,
  useInfiniteQuery,
  useMutation,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { api } from "@/lib/api/client";
import type { ingestion } from "@/lib/api/generated";
import { useTenantKey } from "@/lib/api/queryKeys";
import type { Page } from "@/lib/api/types";
import { useSession } from "@/lib/auth/session";

type S = ingestion.components["schemas"];
export type Source = S["Source"];
export type SourceKind = S["SourceKind"];
export type SourceStatus = S["SourceStatus"];
export type SourceState = SourceStatus["state"];
export type SourceCreate = S["SourceCreate"];
export type SourceUpdate = S["SourceUpdate"];
export type ImportRun = S["ImportRun"];
export type ImportMode = "incremental" | "rescan" | "retry";
export type ActionableError = S["ActionableError"];
export type Counts = S["Counts"];
export type QuarantineEntry = S["QuarantineEntry"];
export type IngestedSession = S["Session"];
export type SessionProject = S["SessionProject"];
export type Project = S["Project"];
export type ProjectDetail = S["ProjectDetail"];
export type Root = S["Root"];
export type ToolKind = S["ToolKind"];
export type DiscoveredTool = S["Tool"];
export type RemoteKind = S["RemoteKind"];
export type CloudAgent = S["CloudAgent"];
export type Connection = S["Connection"];
export type ConnectionCreate = S["ConnectionCreate"];
export type ConnectionProvider = S["ConnectionProvider"];
export type ConnectionScope = S["ConnectionScope"];
export type SignInKind = S["SignInStart"]["kind"];
export const CONNECTIONS_PATH = "/api/v1/ingestion/connections";
export type SessionTokens = S["Tokens"];

export const SOURCE_KIND_LABEL: Record<SourceKind, string> = {
  claude_code: "Claude Code",
  codex: "Codex",
  copilot: "Copilot CLI",
  normalized_batch: "Normalized batch",
  github_copilot: "GitHub Copilot",
  openai: "OpenAI API",
  anthropic: "Anthropic Managed Agents",
  copilot_studio: "Microsoft Copilot Studio",
};

export const SOURCE_STATE: Record<
  SourceState,
  { label: string; tone: "ok" | "warn" | "bad" | "neutral" }
> = {
  never_synced: { label: "Never imported", tone: "neutral" },
  queued: { label: "Queued", tone: "warn" },
  running: { label: "Importing", tone: "warn" },
  ok: { label: "Up to date", tone: "ok" },
  partial: { label: "Partly imported", tone: "warn" },
  error: { label: "Failing", tone: "bad" },
  disabled: { label: "Disabled", tone: "neutral" },
};

export const ERROR_ACTION: Record<ActionableError["action"], string> = {
  retry: "Retry the import. Files whose last read failed are read again.",
  check_mount: "Check that the folder is mounted read-only into the ingestion service, then retry.",
  raise_limit: "Ask the platform operator to raise the import limit, then retry.",
  contact_operator: "Contact the platform operator; this needs a fix on the server.",
  renew_license: "Renew the ingestion licence in Licensing, then retry.",
};

export const QUARANTINE_CODE: Record<QuarantineEntry["code"], string> = {
  invalid_json: "Line is not valid JSON",
  not_an_object: "Line is not a JSON object",
  record_too_large: "Line is larger than the record limit",
  invalid_encoding: "Line is not valid UTF-8",
  invalid_timestamp: "Timestamp cannot be read",
  invalid_usage: "Token counts are invalid",
  missing_identity: "Session or message ID is missing",
  invalid_item: "Item does not match the expected shape",
  unsupported_shape: "Transcript format is not supported yet",
};

/** Organization behind each coding tool, recorded as the registered agent's provider. */
export const TOOL_PROVIDER: Record<DiscoveredTool["kind"], string> = {
  claude_code: "Anthropic",
  codex: "OpenAI",
  copilot: "GitHub",
};

export function useCloudConnections(enabled = true) {
  const key = useTenantKey();
  const { me } = useSession();
  return useInfiniteQuery({
    queryKey: key("ingestion", "connections", me?.user.id ?? ""),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      api<Page<Connection>>(CONNECTIONS_PATH, { query: { cursor: pageParam }, signal }),
    getNextPageParam: (page) => page.next_cursor,
    refetchInterval: 15000,
    enabled,
  });
}

export function useConnectionProviders(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("ingestion", "connection-providers"),
    queryFn: ({ signal }) =>
      api<{ items: ConnectionProvider[] }>("/api/v1/ingestion/connection-providers", { signal }),
    staleTime: 60_000,
    enabled,
  });
}

export function useConnectionScopes(connectionId: string) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("ingestion", "connection-scopes", connectionId),
    queryFn: ({ signal }) =>
      api<{ items: ConnectionScope[] }>(
        `${CONNECTIONS_PATH}/${encodeURIComponent(connectionId)}/scopes`,
        { signal },
      ),
    gcTime: 0,
    retry: false,
  });
}

/** Billable tokens (reasoning is part of output). Null when no category was reported. */
export function tokenTotal(tokens: SessionTokens): number | null {
  const reported = [tokens.input_uncached, tokens.cache_read, tokens.cache_write, tokens.output];
  const counts = reported.filter((v): v is number => v !== null);
  return counts.length ? counts.reduce((sum, v) => sum + v, 0) : null;
}

/** An active local tool not mapped to an agent yet. */
export function isUnregistered(tool: DiscoveredTool): boolean {
  return tool.session_count > 0 && tool.sources.some((s) => s.agent_id === null);
}

export function isBusy(source: Pick<Source, "status">): boolean {
  return source.status.state === "queued" || source.status.state === "running";
}

export function useSources() {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("ingestion", "sources"),
    queryFn: ({ signal }) =>
      api<Page<Source>>("/api/v1/ingestion/sources", { query: { limit: 50 }, signal }),
    refetchInterval: (query) => (query.state.data?.items.some(isBusy) ? 1500 : false),
  });
}

export function useRoots(enabled: boolean) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("ingestion", "roots"),
    queryFn: ({ signal }) => api<{ items: Root[] }>("/api/v1/ingestion/roots", { signal }),
    enabled,
  });
}

export function useCreateSource() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: SourceCreate) =>
      api<Source>("/api/v1/ingestion/sources", { method: "POST", body }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("ingestion", "sources") }),
  });
}

export function useUpdateSource() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: SourceUpdate & { id: string }) =>
      api<Source>(`/api/v1/ingestion/sources/${encodeURIComponent(id)}`, {
        method: "PATCH",
        body,
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("ingestion", "sources") }),
  });
}

/** Queues an import; a source has at most one queued or running import (409 otherwise). */
export function useStartImport() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ sourceId, mode }: { sourceId: string; mode: ImportMode }) =>
      api<ImportRun>(`/api/v1/ingestion/sources/${encodeURIComponent(sourceId)}/imports`, {
        method: "POST",
        body: { mode },
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("ingestion") }),
  });
}

export function useQuarantine(sourceId: string, enabled: boolean) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("ingestion", "quarantine", sourceId),
    queryFn: ({ signal }) =>
      api<Page<QuarantineEntry>>(
        `/api/v1/ingestion/sources/${encodeURIComponent(sourceId)}/quarantine`,
        { query: { limit: 20 }, signal },
      ),
    enabled,
  });
}

type SessionFilters = { kind: string; mapped: string; owner?: string };

function sessionFilters(filters: SessionFilters) {
  return {
    kind: filters.kind || null,
    mapped: filters.mapped === "" ? null : filters.mapped === "yes",
    imported_by: filters.owner === "mine" ? ("me" as const) : null,
  };
}

export function useIngestedSessions(
  filters: SessionFilters & { projectKey?: string },
  cursor: string | null,
) {
  const key = useTenantKey();
  const query = {
    ...sessionFilters(filters),
    project_key: filters.projectKey || null,
    cursor,
    limit: 10,
  };
  return useQuery({
    queryKey: key("ingestion", "sessions", query),
    queryFn: ({ signal }) =>
      api<Page<IngestedSession>>("/api/v1/ingestion/sessions", { query, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useSessionProjects(filters: SessionFilters, cursor: string | null) {
  const key = useTenantKey();
  const query = { ...sessionFilters(filters), cursor, limit: 10 };
  return useQuery({
    queryKey: key("ingestion", "session-projects", query),
    queryFn: ({ signal }) =>
      api<Page<SessionProject>>("/api/v1/ingestion/sessions/by-project", { query, signal }),
  });
}

export function useIngestedSession(id: string) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("ingestion", "session", id),
    queryFn: ({ signal }) =>
      api<IngestedSession>(`/api/v1/ingestion/sessions/${encodeURIComponent(id)}`, { signal }),
  });
}

export function useProjects(cursor: string | null) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("ingestion", "projects", cursor),
    queryFn: ({ signal }) =>
      api<Page<Project>>("/api/v1/ingestion/projects", { query: { cursor, limit: 10 }, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useProject(projectKey: string) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("ingestion", "project", projectKey),
    queryFn: ({ signal }) =>
      api<ProjectDetail>(`/api/v1/ingestion/projects/${encodeURIComponent(projectKey)}`, {
        signal,
      }),
    enabled: Boolean(projectKey),
  });
}

export function useSetProjectMapping() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({
      projectKey,
      agentId,
      alias,
    }: {
      projectKey: string;
      agentId?: string | null;
      alias?: string | null;
    }) => {
      const body: Record<string, string | null> = {};
      if (agentId !== undefined) body.agent_id = agentId;
      if (alias !== undefined) body.alias = alias;
      return api<Project>(`/api/v1/ingestion/projects/${encodeURIComponent(projectKey)}/mapping`, {
        method: "PUT",
        body,
      });
    },
    onSuccess: () => client.invalidateQueries({ queryKey: key("ingestion") }),
  });
}

export function useTools(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("ingestion", "tools"),
    queryFn: ({ signal }) =>
      api<{ items: DiscoveredTool[] }>("/api/v1/ingestion/tools", { signal }),
    enabled,
  });
}

/**
 * Registers a coding tool found in imported sessions as an external agent owned by the caller,
 * then maps the tool's unmapped sources to it. Ingestion then attributes those sessions, and the
 * usage and cost already recorded for them, to the new agent. The idempotency key makes a retry
 * after a failed mapping reuse the agent instead of registering a second one.
 */
export function useRegisterTool() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async (tool: DiscoveredTool) => {
      const label = SOURCE_KIND_LABEL[tool.kind];
      const unmapped = tool.sources.filter((s) => s.agent_id === null);
      const agent = await api<{ id: string; name: string }>("/api/v1/registry/agents", {
        method: "POST",
        headers: { "Idempotency-Key": `discovered:${tool.kind}:${unmapped[0]?.id ?? "none"}` },
        body: {
          kind: "assistant",
          name: label,
          description: `${label} sessions imported from this machine.`,
          provider: TOOL_PROVIDER[tool.kind],
          tags: ["coding-agent", "imported"],
          capabilities: [],
          visibility: "private",
          lifecycle: "active",
        },
      });
      for (const source of unmapped)
        await api<Source>(`/api/v1/ingestion/sources/${encodeURIComponent(source.id)}`, {
          method: "PATCH",
          body: { agent_id: agent.id },
        });
      return agent;
    },
    onSettled: () =>
      Promise.all(
        [key("ingestion"), key("registry"), key("finops")].map((queryKey) =>
          client.invalidateQueries({ queryKey }),
        ),
      ),
  });
}
