/** Evaluations API, typed from contracts/http/evaluations/v1/openapi.yaml. */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, idempotencyKey } from "@/lib/api/client";
import type { evaluations } from "@/lib/api/generated";
import { useTenantKey } from "@/lib/api/queryKeys";

type Schemas = evaluations.components["schemas"];
export type Dataset = Schemas["Dataset"];
export type DatasetPage = Schemas["DatasetPage"];
export type EvalCase = Schemas["Case"];
export type EvalRunSummary = Schemas["RunSummary"];
export type EvalRun = Schemas["Run"];
export type EvalRunPage = Schemas["RunPage"];
export type EvalRunInput = Schemas["RunInput"];
export type EvalOutcome = Schemas["Outcome"];
export type CaseStatus = Schemas["CaseStatus"];
export type EvalRunMode = Schemas["RunMode"];
export type DatasetInput = Schemas["DatasetInput"];
export type CaseInput = Schemas["CaseInput"];

export const OUTCOME: Record<EvalOutcome, { label: string; tone: "ok" | "bad" | "warn" }> = {
  passed: { label: "Passed", tone: "ok" },
  failed: { label: "Failed", tone: "bad" },
  error: { label: "Error", tone: "warn" },
};

export const CASE_STATUS: Record<CaseStatus, { label: string; tone: "ok" | "bad" | "warn" }> = {
  passed: { label: "Passed", tone: "ok" },
  failed: { label: "Failed", tone: "bad" },
  errored: { label: "Errored", tone: "warn" },
};

export const MODE_LABEL: Record<EvalRunMode, string> = {
  supplied: "Supplied outputs",
  live: "Live run",
};

export function useDatasets(filters: { agentId?: string; cursor?: string | null }, limit = 50) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("evaluations", "datasets", filters, limit),
    queryFn: ({ signal }) =>
      api<DatasetPage>("/api/v1/evaluations/datasets", {
        query: { agent_id: filters.agentId, cursor: filters.cursor, limit },
        signal,
      }),
    placeholderData: keepPreviousData,
  });
}

export function useCases(datasetId: string | null) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("evaluations", "cases", datasetId),
    queryFn: ({ signal }) =>
      api<Schemas["CaseList"]>(
        `/api/v1/evaluations/datasets/${encodeURIComponent(datasetId ?? "")}/cases`,
        { signal },
      ),
    enabled: Boolean(datasetId),
  });
}

export function useEvalRuns(
  filters: { datasetId?: string; agentId?: string; cursor?: string | null },
  limit = 15,
  enabled = true,
) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("evaluations", "runs", filters, limit),
    queryFn: ({ signal }) =>
      api<EvalRunPage>("/api/v1/evaluations/runs", {
        query: {
          dataset_id: filters.datasetId,
          agent_id: filters.agentId,
          cursor: filters.cursor,
          limit,
        },
        signal,
      }),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useEvalRun(runId: string | null) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("evaluations", "run", runId),
    queryFn: ({ signal }) =>
      api<EvalRun>(`/api/v1/evaluations/runs/${encodeURIComponent(runId ?? "")}`, { signal }),
    enabled: Boolean(runId),
  });
}

export function useCreateEvalRun() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: EvalRunInput) =>
      api<EvalRun>("/api/v1/evaluations/runs", {
        method: "POST",
        body,
        headers: { "Idempotency-Key": idempotencyKey() },
      }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: key("evaluations") });
      void client.invalidateQueries({ queryKey: key("governance") });
    },
  });
}

/** Creates the dataset, then adds its cases one by one (the contract has no bulk case route). */
export function useCreateDataset() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({ dataset, cases }: { dataset: DatasetInput; cases: CaseInput[] }) => {
      const created = await api<Dataset>("/api/v1/evaluations/datasets", {
        method: "POST",
        body: dataset,
      });
      for (const body of cases)
        await api<EvalCase>(
          `/api/v1/evaluations/datasets/${encodeURIComponent(created.id)}/cases`,
          { method: "POST", body },
        );
      return created;
    },
    onSettled: () => client.invalidateQueries({ queryKey: key("evaluations") }),
  });
}

export function passRateText(rate: string): string {
  return `${(Number(rate) * 100).toFixed(1)}%`;
}
