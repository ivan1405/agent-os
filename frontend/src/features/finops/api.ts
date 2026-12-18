/** FinOps API (usage, budgets, rates). Provisional until contracts/http/finops/v1/openapi.yaml exists. */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, apiUrl } from "@/lib/api/client";
import { useTenantKey } from "@/lib/api/queryKeys";
import type { DecimalString, Freshness, Page, PricingStatus } from "@/lib/api/types";

export type UsageSource = "runtime" | "claude_code" | "codex";
export type GroupBy = "model" | "agent" | "team" | "source";

export const SOURCE_LABEL: Record<UsageSource, string> = {
  runtime: "Native runtime",
  claude_code: "Claude Code",
  codex: "Codex",
};

export interface UsageFilters {
  range: string;
  tz: string;
  agent: string;
  source: string;
  provider: string;
  model: string;
  group: GroupBy;
}

export interface UsageBreakdownRow {
  key: string;
  label: string;
  provider: string | null;
  uncached_input: number;
  cache_read: number;
  cache_write: number;
  output: number;
  rate_version: string | null;
  cost: DecimalString | null;
  pricing_status: PricingStatus;
}

export interface UsageSummary {
  freshness: Freshness;
  currency: string;
  time_zone: string;
  from: string;
  to: string;
  sources: { source: UsageSource; last_synced_at: string | null }[];
  totals: {
    cost: DecimalString;
    priced_token_share: DecimalString;
    tokens: number;
    cache_read_tokens: number;
    output_tokens: number;
    native_runs: number;
    imported_sessions: number;
    completed_runs: number;
    succeeded_runs: number;
    p95_latency_ms: number | null;
    agents_missing_telemetry: number;
  };
  daily: { day: string; by_source: Record<UsageSource, DecimalString>; total: DecimalString }[];
  breakdown: UsageBreakdownRow[];
}

export interface UsageRecord {
  id: string;
  occurred_at: string;
  source: UsageSource;
  agent: { id: string; name: string } | null;
  team: string | null;
  provider: string;
  model: string;
  events: number;
  uncached_input: number;
  cache_read: number;
  cache_write: number;
  output: number;
  cost: DecimalString | null;
  pricing_status: PricingStatus;
  rate_version: string | null;
}

export interface UsageFacets {
  agents: { id: string; name: string }[];
  providers: string[];
  models: string[];
}

export interface Budget {
  id: string;
  name: string;
  scope: { type: "tenant" | "team" | "agent"; ref: string };
  limit: DecimalString;
  spent: DecimalString;
  currency: string;
  warn_at: DecimalString;
  enforcement: "advisory" | "block";
  period: "monthly";
  resets_at: string;
  note: string | null;
}

export interface Rate {
  id: string;
  provider: string;
  model: string;
  input_per_mtok: DecimalString | null;
  cache_read_per_mtok: DecimalString | null;
  cache_write_per_mtok: DecimalString | null;
  output_per_mtok: DecimalString | null;
  currency: string;
  version: string;
  effective_from: string;
  pricing_status: PricingStatus;
  source: "catalog" | "tenant_override";
}

function summaryQuery(filters: UsageFilters) {
  return {
    range: filters.range,
    tz: filters.tz,
    agent_id: filters.agent,
    source: filters.source,
    provider: filters.provider,
    model: filters.model,
    group_by: filters.group,
  };
}

export function useUsageSummary(filters: UsageFilters) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("finops", "usage-summary", filters),
    queryFn: ({ signal }) =>
      api<UsageSummary>("/api/v1/usage/summary", { query: summaryQuery(filters), signal }),
    placeholderData: keepPreviousData,
  });
}

export function useUsageFacets() {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("finops", "usage-facets"),
    queryFn: ({ signal }) => api<UsageFacets>("/api/v1/usage/facets", { signal }),
  });
}

export function useUsageRecords(
  filters: UsageFilters & { day: string | null; key: string | null },
  cursor: string | null,
) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("finops", "usage-records", filters, cursor),
    queryFn: ({ signal }) =>
      api<Page<UsageRecord> & { total?: number }>("/api/v1/usage/records", {
        query: {
          ...summaryQuery(filters),
          day: filters.day,
          group_key: filters.key,
          cursor,
          limit: 10,
        },
        signal,
      }),
    enabled: Boolean(filters.day || filters.key),
    placeholderData: keepPreviousData,
  });
}

export function usageExportUrl(filters: UsageFilters): string {
  return apiUrl("/api/v1/usage/records.csv", summaryQuery(filters));
}

export function useBudgets(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("finops", "budgets"),
    queryFn: ({ signal }) =>
      api<{ items: Budget[]; freshness: Freshness }>("/api/v1/budgets", { signal }),
    enabled,
  });
}

export function useUpdateBudget() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({
      id,
      ...body
    }: {
      id: string;
      limit: DecimalString;
      warn_at: DecimalString;
      enforcement: Budget["enforcement"];
    }) => api<Budget>(`/api/v1/budgets/${encodeURIComponent(id)}`, { method: "PUT", body }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("finops", "budgets") }),
  });
}

export function useRates() {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("finops", "rates"),
    queryFn: ({ signal }) => api<Page<Rate>>("/api/v1/rates", { signal }),
  });
}
