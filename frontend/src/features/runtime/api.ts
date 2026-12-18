/** Runtime API on contracts/http/runtime/v1 (generated types). */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import type { Tone } from "@/components/ui/Badge";
import { api, idempotencyKey } from "@/lib/api/client";
import type { runtime } from "@/lib/api/generated";
import { useTenantKey } from "@/lib/api/queryKeys";
import type { Page, PricingStatus } from "@/lib/api/types";

type RT = runtime.components["schemas"];
export type Run = RT["Run"];
export type RunSummary = RT["RunSummary"];
export type RunStatus = RunSummary["status"];
export type RunMode = RunSummary["mode"];
export type RunCreate = RT["RunCreate"];
export type Execution = RunSummary["execution"];
export type RuntimeTool = RT["Tool"];

export const RUN_STATUS_LABEL: Record<RunStatus, string> = {
  queued: "Queued",
  running: "Running",
  succeeded: "Succeeded",
  failed: "Failed",
  cancelled: "Cancelled",
  timed_out: "Timed out",
};

export const RUN_STATUS_TONE: Record<RunStatus, Tone> = {
  queued: "neutral",
  running: "accent",
  succeeded: "ok",
  failed: "bad",
  cancelled: "neutral",
  timed_out: "bad",
};

export const RUN_MODE_LABEL: Record<RunMode, string> = {
  playground: "Playground",
  api: "API",
  mcp: "MCP",
  evaluation: "Evaluation",
};

const TERMINAL: RunStatus[] = ["succeeded", "failed", "cancelled", "timed_out"];
export const isTerminal = (status: RunStatus) => TERMINAL.includes(status);

export function executionLabel(e: Execution): string {
  return `${e.provider}/${e.model}`;
}

/** Simulated runs used the deterministic local provider and carry no real spend. */
export function runPricing(run: Pick<Run, "execution" | "usage">): PricingStatus {
  if (run.execution.simulated) return "simulated";
  return run.usage.pricing_status === "priced" ? "priced" : "unpriced";
}

export interface RunFilters {
  agentId?: string;
  agentVersion?: number | null;
  status?: string;
  cursor?: string | null;
}

export function useRuns(filters: RunFilters, limit = 20) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("runtime", "runs", filters, limit),
    queryFn: ({ signal }) =>
      api<Page<RunSummary>>("/api/v1/runtime/runs", {
        query: {
          agent_id: filters.agentId || undefined,
          agent_version: filters.agentVersion ?? undefined,
          status: filters.status || undefined,
          cursor: filters.cursor ?? undefined,
          limit,
        },
        signal,
      }),
    placeholderData: keepPreviousData,
  });
}

/** One run; polls until it reaches a terminal status. */
export function useRun(runId: string | null) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("runtime", "run", runId),
    queryFn: ({ signal }) =>
      api<Run>(`/api/v1/runtime/runs/${encodeURIComponent(runId ?? "")}`, { signal }),
    enabled: !!runId,
    refetchInterval: (query) =>
      query.state.data && isTerminal(query.state.data.status) ? false : 1000,
  });
}

export function useStartRun() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: RunCreate) =>
      api<Run>("/api/v1/runtime/runs", {
        method: "POST",
        body,
        headers: { "Idempotency-Key": idempotencyKey() },
      }),
    onSuccess: (run) => {
      client.setQueryData(key("runtime", "run", run.id), run);
      void client.invalidateQueries({ queryKey: key("runtime", "runs") });
    },
  });
}

export function useCancelRun() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (runId: string) =>
      api<RunSummary>(`/api/v1/runtime/runs/${encodeURIComponent(runId)}/cancel`, {
        method: "POST",
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("runtime") }),
  });
}

export function useRuntimeTools(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("runtime", "tools"),
    queryFn: ({ signal }) => api<{ items: RuntimeTool[] }>("/api/v1/runtime/tools", { signal }),
    staleTime: 5 * 60_000,
    enabled,
  });
}
