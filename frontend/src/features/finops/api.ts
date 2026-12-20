/**
 * Cost API, typed from contracts/http/finops/v1/openapi.yaml, plus run and session telemetry from
 * contracts/http/observability/v1/openapi.yaml. All windows are UTC.
 */
import {
  keepPreviousData,
  useMutation,
  useQueries,
  useQuery,
  useQueryClient,
} from "@tanstack/react-query";
import { useMemo } from "react";
import { api } from "@/lib/api/client";
import type { finops, observability } from "@/lib/api/generated";
import { useTenantKey } from "@/lib/api/queryKeys";
import { useCan, useModuleState } from "@/lib/capabilities/CapabilitiesProvider";
import type { PricingStatus } from "@/lib/api/types";

type F = finops.components["schemas"];
type O = observability.components["schemas"];

export type CostGroup = F["CostGroupOut"];
export type CurrencyCost = F["CurrencyCost"];
export type CostSummary = F["SummaryOut"];
export type CostBreakdown = F["BreakdownOut"];
export type BreakdownItem = F["BreakdownItemOut"];
export type SplitDimension = NonNullable<CostBreakdown["split"]>;
export type CostSeries = F["SeriesOut"];
export type SeriesGroup = F["SeriesGroupOut"];
export type Granularity = CostSeries["granularity"];
export type TenantSpendList = F["TenantSpendList"];
export type MemberTeam = F["MemberTeamOut"];
export type MemberTeamList = F["MemberTeamList"];
export type CostDimension = CostBreakdown["dimension"];
export type CostGroupBy = Exclude<CostDimension, "date" | "session">;
export type CostLine = F["CostLineOut"];
export type CostLinePage = F["CostLinePage"];
export type CostBasis = CostLine["basis"];
export type TokenTotals = F["TokenTotals"];
export type Budget = F["BudgetOut"];
export type BudgetInput = F["BudgetIn"];
export type BudgetPatch = F["BudgetPatch"];
export type BudgetList = F["BudgetList"];
export type BudgetScope = Budget["scope"];
export type PriceVersion = F["PriceVersionOut"];
export type PriceVersionInput = F["PriceVersionIn"];
export type PriceVersionList = F["PriceVersionList"];
export type RateCategory = keyof F["RatesIn"];
export type RepricingInput = F["RepricingIn"];
export type Repricing = F["RepricingOut"];
export type Allocation = F["AllocationOut"];
export type AllocationList = F["AllocationList"];
export type Overview = O["OverviewOut"];
export type UsageSource = O["SourceTelemetryOut"]["source"];

export const SOURCES: UsageSource[] = ["native", "claude_code", "codex", "copilot"];

export const SOURCE_LABEL: Record<UsageSource, string> = {
  native: "Native runtime",
  claude_code: "Claude Code",
  codex: "Codex",
  copilot: "Copilot CLI",
};

export const BASIS_LABEL: Record<CostBasis, string> = {
  provider_reported: "Provider reported",
  estimated: "Estimated",
  unpriced: "Unpriced",
};

export const RATE_CATEGORIES: { key: RateCategory; label: string }[] = [
  { key: "input_uncached", label: "Uncached input" },
  { key: "cache_read", label: "Cache read" },
  { key: "cache_write", label: "Cache write" },
  { key: "output", label: "Output" },
];

export const RANGE_DAYS: Record<string, number> = {
  "7d": 7,
  "30d": 30,
  "90d": 90,
  "180d": 180,
  "365d": 365,
};

/** FinOps keys for usage with no team or no known person. */
export const UNASSIGNED_TEAM = "unassigned";
export const UNATTRIBUTED = "unattributed";
export const OTHER_GROUP = "other";

/** Days for short windows, ISO weeks up to a quarter, months beyond. */
export function defaultGranularity(range: string): Granularity {
  const days = RANGE_DAYS[range] ?? 30;
  return days <= 31 ? "day" : days <= 120 ? "week" : "month";
}

export interface UsageFilters {
  range: string;
  agent: string;
  source: string;
  provider: string;
  model: string;
  group: CostGroupBy;
  /** Only usage imported for the signed-in user (`imported_by=me`). */
  mine?: boolean;
  assistantsOnly?: boolean;
  /** Drill-down scope: one team, then one person within it. */
  team?: string;
  person?: string;
}

/** A drill-down from the chart (one UTC day) or the breakdown table (one group). */
export interface CostDrill {
  day: string | null;
  group: CostGroupBy | null;
  key: string | null;
}

/** Whole UTC days ending at the next UTC midnight, matching the services' UTC day buckets. */
export function usageWindow(range: string, now = Date.now()): { from: string; until: string } {
  const days = RANGE_DAYS[range] ?? 30;
  const until = new Date(now);
  until.setUTCHours(0, 0, 0, 0);
  until.setUTCDate(until.getUTCDate() + 1);
  const from = new Date(until);
  from.setUTCDate(from.getUTCDate() - days);
  return { from: from.toISOString(), until: until.toISOString() };
}

/** FinOps rejects windows longer than 400 days. */
const MAX_WINDOW_DAYS = 366;

/** Whole UTC days from the day of `since` through today, at most a year back. Null without `since`. */
export function sinceWindow(
  since: string | null | undefined,
  now = Date.now(),
): { from: string; until: string } | null {
  if (!since) return null;
  const { until } = usageWindow("1d", now);
  const earliest = Date.parse(until) - MAX_WINDOW_DAYS * 86_400_000;
  const from = new Date(Math.max(Date.parse(since), earliest));
  from.setUTCHours(0, 0, 0, 0);
  return { from: from.toISOString(), until };
}

export function dayWindow(day: string): { from: string; until: string } {
  const from = new Date(`${day}T00:00:00Z`);
  const until = new Date(from);
  until.setUTCDate(until.getUTCDate() + 1);
  return { from: from.toISOString(), until: until.toISOString() };
}

/** Every UTC day in a window, oldest first, as YYYY-MM-DD. */
export function daysIn(window: { from: string; until: string }): string[] {
  const days: string[] = [];
  for (let t = Date.parse(window.from); t < Date.parse(window.until); t += 86_400_000)
    days.push(new Date(t).toISOString().slice(0, 10));
  return days;
}

function filterQuery(f: UsageFilters) {
  return {
    ...usageWindow(f.range),
    agent_id: f.agent || null,
    source: f.source || null,
    assistants_only: f.assistantsOnly ? "true" : null,
    provider: f.provider || null,
    model: f.model || null,
    imported_by: f.mine ? "me" : null,
    team: f.team || null,
    person: f.person || null,
  };
}

const DRILL_PARAM: Record<CostGroupBy, string> = {
  agent: "agent_id",
  team: "team",
  person: "person",
  model: "model",
  provider: "provider",
  source: "source",
};

/** Totals are per currency; never add amounts across currencies. */
export function primaryCost(costs: CurrencyCost[]): {
  amount: string | null;
  currency: string;
  others: number;
} {
  const first = costs[0];
  return first
    ? { amount: first.total, currency: first.currency, others: costs.length - 1 }
    : { amount: null, currency: "USD", others: 0 };
}

/** Records without a rate or without token counts carry no estimate; they are counted, not guessed. */
export function groupPricing(
  group: Pick<
    CostGroup,
    "records" | "estimated_records" | "provider_reported_records" | "missing_rate_records"
  > & { missing_token_records?: number },
): PricingStatus {
  const priced = group.estimated_records + group.provider_reported_records;
  const unpriced = group.missing_rate_records + (group.missing_token_records ?? 0);
  if (group.records > 0 && priced === 0) return "unpriced";
  return unpriced > 0 ? "mixed" : "priced";
}

/** Model breakdown keys are `provider/model`; filters take the two parts separately. */
export function splitModelKey(key: string): { provider: string | null; model: string } {
  const at = key.indexOf("/");
  return at < 0
    ? { provider: null, model: key }
    : { provider: key.slice(0, at), model: key.slice(at + 1) };
}

export function linePricing(line: Pick<CostLine, "basis" | "simulated">): PricingStatus {
  if (line.basis === "unpriced") return "unpriced";
  return line.simulated ? "simulated" : "priced";
}

export function tokenSum(t: TokenTotals): number {
  return t.input_uncached + t.cache_read + t.cache_write + t.output;
}

export function useCostSummary(f: UsageFilters) {
  const key = useTenantKey();
  const query = filterQuery(f);
  return useQuery({
    queryKey: key("finops", "summary", query),
    queryFn: ({ signal }) => api<CostSummary>("/api/v1/finops/summary", { query, signal }),
    placeholderData: keepPreviousData,
  });
}

export function useCostBreakdown(
  f: UsageFilters,
  dimension: CostDimension,
  enabled = true,
  split: SplitDimension | null = null,
) {
  const key = useTenantKey();
  const query = { ...filterQuery(f), dimension, split };
  return useQuery({
    queryKey: key("finops", "breakdown", query),
    queryFn: ({ signal }) => api<CostBreakdown>("/api/v1/finops/breakdown", { query, signal }),
    placeholderData: keepPreviousData,
    enabled,
  });
}

/** Spend per UTC period, one series per top group of `dimension` (or the total). */
export function useCostSeries(
  f: UsageFilters,
  granularity: Granularity,
  dimension: SplitDimension | null,
  top = 6,
) {
  const key = useTenantKey();
  const query = { ...filterQuery(f), granularity, dimension, top };
  return useQuery({
    queryKey: key("finops", "series", query),
    queryFn: ({ signal }) => api<CostSeries>("/api/v1/finops/series", { query, signal }),
    placeholderData: keepPreviousData,
  });
}

/** The same filters over the window just before, for period-over-period deltas. */
export function usePreviousSummary(f: UsageFilters) {
  const key = useTenantKey();
  const current = filterQuery(f);
  const query = { ...current, ...usageWindow(f.range, Date.parse(current.from) - 1) };
  return useQuery({
    queryKey: key("finops", "summary", query),
    queryFn: ({ signal }) => api<CostSummary>("/api/v1/finops/summary", { query, signal }),
  });
}

/** Platform operators: spend per tenant across the deployment. */
export function useTenantSpend(range: string, enabled: boolean) {
  const key = useTenantKey();
  const query = usageWindow(range);
  return useQuery({
    queryKey: key("finops", "platform", query),
    queryFn: ({ signal }) =>
      api<TenantSpendList>("/api/v1/finops/platform/tenants", { query, signal }),
    enabled,
  });
}

export function useMemberTeams(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("finops", "member-teams"),
    queryFn: ({ signal }) => api<MemberTeamList>("/api/v1/finops/member-teams", { signal }),
    enabled,
  });
}

export function useSetMemberTeam() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({
      userId,
      team,
    }: {
      userId: string;
      team: string | null;
    }): Promise<MemberTeam | null> => {
      const path = `/api/v1/finops/member-teams/${encodeURIComponent(userId)}`;
      if (team) return api<MemberTeam>(path, { method: "PUT", body: { team } });
      await api(path, { method: "DELETE" });
      return null;
    },
    onSuccess: () => client.invalidateQueries({ queryKey: key("finops") }),
  });
}

/** Cost groups for an explicit window keyed by group key; `enabled` is false without FinOps. */
export function useCostGroups(
  dimension: CostDimension,
  window: { from: string; until: string } | null,
  source = "",
) {
  const key = useTenantKey();
  const available = useModuleState("finops") === "available";
  const allowed = useCan("finops.cost.read");
  const query = { ...window, source: source || null, dimension };
  const breakdown = useQuery({
    queryKey: key("finops", "breakdown", query),
    queryFn: ({ signal }) => api<CostBreakdown>("/api/v1/finops/breakdown", { query, signal }),
    placeholderData: keepPreviousData,
    enabled: available && allowed && window !== null,
  });
  const groups = useMemo(
    () => new Map<string, CostGroup>((breakdown.data?.items ?? []).map((g) => [g.key, g])),
    [breakdown.data],
  );
  return { enabled: available && allowed, groups, query: breakdown };
}

/** Provider and model filter options for the window, independent of the other filters. */
export function useCostFacet(range: string, dimension: "provider" | "model") {
  const key = useTenantKey();
  const query = { ...usageWindow(range), dimension };
  return useQuery({
    queryKey: key("finops", "breakdown", query),
    queryFn: ({ signal }) => api<CostBreakdown>("/api/v1/finops/breakdown", { query, signal }),
    select: (data) =>
      [
        ...new Set(
          data.items.map((item) =>
            dimension === "model" ? splitModelKey(item.key).model : item.key,
          ),
        ),
      ].sort(),
  });
}

export interface DailyCost {
  day: string;
  bySource: Partial<Record<UsageSource, number>>;
  total: number;
}

/** Daily cost per source: one date breakdown per source, combined into UTC day buckets. */
export function useDailyCost(f: UsageFilters) {
  const key = useTenantKey();
  const sources = f.source ? [f.source as UsageSource] : SOURCES;
  const base = filterQuery(f);
  const results = useQueries({
    queries: sources.map((source) => {
      const query = { ...base, source, dimension: "date" as const };
      return {
        queryKey: key("finops", "breakdown", query),
        queryFn: ({ signal }: { signal: AbortSignal }) =>
          api<CostBreakdown>("/api/v1/finops/breakdown", { query, signal }),
        placeholderData: keepPreviousData,
      };
    }),
  });
  const datas = results.map((r) => r.data);
  const days = useMemo(() => {
    const window = { from: base.from, until: base.until };
    const map = new Map<string, DailyCost>(
      daysIn(window).map((day) => [day, { day, bySource: {}, total: 0 }]),
    );
    datas.forEach((data, i) => {
      for (const item of data?.items ?? []) {
        const bucket = map.get(item.key.slice(0, 10));
        const amount = Number(primaryCost(item.costs).amount ?? 0);
        const source = sources[i];
        if (!bucket || !source) continue;
        bucket.bySource[source] = amount;
        bucket.total += amount;
      }
    });
    return [...map.values()];
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [base.from, base.until, ...datas]);
  const failed = results.find((r) => r.isError);
  return {
    days,
    currency: datas.find(Boolean)?.items.find((x) => x.costs[0])?.costs[0]?.currency ?? "USD",
    isPending: results.some((r) => r.isPending),
    error: failed?.error ?? null,
    refetch: () => results.forEach((r) => void r.refetch()),
  };
}

export function useCostLines(f: UsageFilters, drill: CostDrill, cursor: string | null) {
  const key = useTenantKey();
  const query: Record<string, string | number | null> = { ...filterQuery(f), cursor, limit: 10 };
  if (drill.day) Object.assign(query, dayWindow(drill.day));
  if (drill.group === "model" && drill.key !== null) {
    const { provider, model } = splitModelKey(drill.key);
    query.model = model;
    if (provider) query.provider = provider;
  } else if (drill.group && drill.key !== null) query[DRILL_PARAM[drill.group]] = drill.key;
  return useQuery({
    queryKey: key("finops", "cost-lines", query),
    queryFn: ({ signal }) => api<CostLinePage>("/api/v1/finops/cost-lines", { query, signal }),
    enabled: Boolean(drill.day || drill.key !== null),
    placeholderData: keepPreviousData,
  });
}

export function useOverview(f: UsageFilters, enabled: boolean) {
  const key = useTenantKey();
  const query = filterQuery(f);
  return useQuery({
    queryKey: key("observability", "overview", query),
    queryFn: ({ signal }) => api<Overview>("/api/v1/observability/overview", { query, signal }),
    placeholderData: keepPreviousData,
    enabled,
  });
}

export function useBudgets(enabled = true, includeArchived = false) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("finops", "budgets", { includeArchived }),
    queryFn: ({ signal }) =>
      api<BudgetList>("/api/v1/finops/budgets", {
        query: { include_archived: includeArchived || null },
        signal,
      }),
    enabled,
  });
}

export function useCreateBudget() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: BudgetInput) =>
      api<Budget>("/api/v1/finops/budgets", { method: "POST", body }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("finops", "budgets") }),
  });
}

export function useUpdateBudget() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: BudgetPatch & { id: string }) =>
      api<Budget>(`/api/v1/finops/budgets/${encodeURIComponent(id)}`, { method: "PATCH", body }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("finops", "budgets") }),
  });
}

export function usePriceVersions() {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("finops", "price-versions"),
    queryFn: ({ signal }) => api<PriceVersionList>("/api/v1/finops/price-versions", { signal }),
  });
}

export function useRunRepricing() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: RepricingInput) =>
      api<Repricing>("/api/v1/finops/repricings", { method: "POST", body }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("finops") }),
  });
}

export function useCreatePriceVersion() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: PriceVersionInput) =>
      api<PriceVersion>("/api/v1/finops/price-versions", { method: "POST", body }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("finops") }),
  });
}

export function useAllocations(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("finops", "allocations"),
    queryFn: ({ signal }) => api<AllocationList>("/api/v1/finops/allocations", { signal }),
    enabled,
  });
}

export function useSetAllocation() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: async ({
      agentId,
      team,
    }: {
      agentId: string;
      team: string | null;
    }): Promise<Allocation | null> => {
      const path = `/api/v1/finops/allocations/${encodeURIComponent(agentId)}`;
      if (team) return api<Allocation>(path, { method: "PUT", body: { team } });
      await api(path, { method: "DELETE" });
      return null;
    },
    onSuccess: () => client.invalidateQueries({ queryKey: key("finops") }),
  });
}
