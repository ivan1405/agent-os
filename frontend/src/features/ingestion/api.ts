/** Ingestion API. Provisional until contracts/http/ingestion/v1/openapi.yaml is published. */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api } from "@/lib/api/client";
import { useTenantKey } from "@/lib/api/queryKeys";
import type { DecimalString, Freshness, Page, PricingStatus } from "@/lib/api/types";

export type SourceKind = "claude_code" | "codex";
export type SourceStatus = "idle" | "syncing" | "error" | "paused";

export interface IngestionError {
  id: string;
  code: string;
  message: string;
  /** Redacted reference to the item that failed; never a raw file path. */
  item: string;
  hint: string;
  occurred_at: string;
  retryable: boolean;
}

export interface IngestionSource {
  id: string;
  kind: SourceKind;
  name: string;
  status: SourceStatus;
  last_sync_at: string | null;
  next_sync_at: string | null;
  progress: { processed: number; total: number } | null;
  counts: {
    projects: number;
    sessions: number;
    messages: number;
    usage_records: number;
    skipped: number;
  };
  errors: IngestionError[];
  parser_revision: string;
}

export interface ImportedSession {
  id: string;
  source: SourceKind;
  project: string;
  model: string;
  started_at: string;
  ended_at: string;
  messages: number;
  tokens: number;
  cost: DecimalString | null;
  pricing_status: PricingStatus;
}

export const SOURCE_KIND_LABEL: Record<SourceKind, string> = {
  claude_code: "Claude Code",
  codex: "Codex",
};

export function useSources() {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("ingestion", "sources"),
    queryFn: ({ signal }) =>
      api<{ items: IngestionSource[]; freshness: Freshness }>("/api/v1/ingestion/sources", {
        signal,
      }),
    refetchInterval: (query) =>
      query.state.data?.items.some((s) => s.status === "syncing") ? 2000 : false,
  });
}

export function useImportedSessions(source: string, cursor: string | null) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("ingestion", "sessions", source, cursor),
    queryFn: ({ signal }) =>
      api<Page<ImportedSession> & { total?: number }>("/api/v1/ingestion/sessions", {
        query: { source, cursor, limit: 10 },
        signal,
      }),
    placeholderData: keepPreviousData,
  });
}

export function useSyncSource() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (sourceId: string) =>
      api<IngestionSource>(`/api/v1/ingestion/sources/${encodeURIComponent(sourceId)}/sync`, {
        method: "POST",
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("ingestion") }),
  });
}

export function useRetryError() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ sourceId, errorId }: { sourceId: string; errorId: string }) =>
      api<IngestionSource>(
        `/api/v1/ingestion/sources/${encodeURIComponent(sourceId)}/errors/${encodeURIComponent(errorId)}/retry`,
        { method: "POST" },
      ),
    onSuccess: () => client.invalidateQueries({ queryKey: key("ingestion") }),
  });
}
