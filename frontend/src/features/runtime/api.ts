/** Runtime API. Provisional until contracts/http/runtime/v1/openapi.yaml is published. */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api/client";
import { useTenantKey } from "@/lib/api/queryKeys";
import type { DecimalString, Page, PricingStatus } from "@/lib/api/types";

export type RunStatus = "queued" | "running" | "succeeded" | "failed" | "timed_out" | "cancelled";
/** "deterministic" is the local test provider: no network, simulated usage. */
export type ExecutionMode = "deterministic" | "live";

export interface RunSummary {
  id: string;
  agent_id: string;
  agent_name: string;
  /** What exactly ran: "Draft v4 · r12" or a published version such as "v3". */
  version_label: string;
  version: string | null;
  draft_revision: number | null;
  digest: string | null;
  channel: string;
  mode: ExecutionMode;
  model: string;
  status: RunStatus;
  started_at: string;
  duration_ms: number | null;
  input_tokens: number;
  output_tokens: number;
  tool_calls: number;
  cost: DecimalString | null;
  currency: string;
  pricing_status: PricingStatus;
}

export interface RunStep {
  id: string;
  kind: "model" | "tool";
  name: string;
  status: "ok" | "error";
  offset_ms: number;
  duration_ms: number;
  detail: string;
}

export interface RunDetail extends RunSummary {
  output: string | null;
  error: { code: string; message: string } | null;
  steps: RunStep[];
}

export interface RunFilters {
  agent: string;
  status: string;
  mode: string;
  channel: string;
  cursor: string | null;
}

export const RUN_STATUS_LABEL: Record<RunStatus, string> = {
  queued: "Queued",
  running: "Running",
  succeeded: "Succeeded",
  failed: "Failed",
  timed_out: "Timed out",
  cancelled: "Cancelled",
};

export const RUN_STATUS_TONE = {
  queued: "neutral",
  running: "warn",
  succeeded: "ok",
  failed: "bad",
  timed_out: "bad",
  cancelled: "neutral",
} as const;

export const MODE_LABEL: Record<ExecutionMode, string> = {
  deterministic: "Deterministic local provider",
  live: "Live inference",
};

export function useRuns(filters: Partial<RunFilters>, limit = 20, enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("runtime", "runs", filters, limit),
    queryFn: ({ signal }) =>
      api<Page<RunSummary> & { total?: number }>("/api/v1/runs", {
        query: {
          agent_id: filters.agent,
          status: filters.status,
          mode: filters.mode,
          channel: filters.channel,
          cursor: filters.cursor,
          limit,
        },
        signal,
      }),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useRun(runId: string) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("runtime", "run", runId),
    queryFn: ({ signal }) =>
      api<RunDetail>(`/api/v1/runs/${encodeURIComponent(runId)}`, { signal }),
  });
}

export interface StartRunRequest {
  agent_id: string;
  /** Run the unsaved-or-saved draft at this revision, or a published version. */
  target: { draft_id: string; revision: number } | { version: string };
  input: string;
}

export function useStartRun() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: StartRunRequest) => api<RunDetail>("/api/v1/runs", { method: "POST", body }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("runtime", "runs") }),
  });
}
