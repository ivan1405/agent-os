import { ChevronRight, RefreshCw, X } from "lucide-react";
import { useMemo, useState, type ReactNode } from "react";
import { Link } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { CostValue, PricingBadge } from "@/components/domain/Cost";
import { ProviderIcon } from "@/components/domain/ProviderIcon";
import { SimulatedTag, StatusPill } from "@/components/ui/Badge";
import { Button, IconButton } from "@/components/ui/Button";
import { cn } from "@/components/ui/cn";
import { Checkbox, FilterSelect, TextInput } from "@/components/ui/Form";
import { FreshnessLine } from "@/components/ui/Freshness";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { Panel, PanelFooter, PanelHeader } from "@/components/ui/Panel";
import { ProgressBar } from "@/components/ui/Progress";
import { QueryView, RequestError } from "@/components/ui/QueryView";
import { Segmented } from "@/components/ui/Segmented";
import { Stat, StatGrid } from "@/components/ui/Stat";
import { EmptyState, LoadingState, PartialDataBanner } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { TimeSeriesChart, type TimeSeriesSeries } from "@/components/ui/TimeSeriesChart";
import { useToast } from "@/components/ui/Toast";
import { errorMessage } from "@/lib/api/errors";
import { useSession } from "@/lib/auth/session";
import { useCan, useModuleState } from "@/lib/capabilities/CapabilitiesProvider";
import {
  browserTimeZone,
  formatCompact,
  formatCount,
  formatDateTime,
  formatDuration,
  formatMoney,
  formatPercent,
  formatRelative,
  timeZoneLabel,
} from "@/lib/format";
import { useCursor, useSearchState } from "@/lib/hooks/useSearchState";
import { providerForModel, providerForRegistry, providerForSource } from "@/lib/providers";
import { usePeopleDirectory } from "@/features/identity/api";
import { isBusy, useSources, useStartImport } from "@/features/ingestion/api";
import { ALL_AGENTS, useAgentNames, useOrgAgents } from "@/features/registry/api";
import {
  BASIS_LABEL,
  OTHER_GROUP,
  SOURCE_LABEL,
  SOURCES,
  UNASSIGNED_TEAM,
  UNATTRIBUTED,
  defaultGranularity,
  groupPricing,
  linePricing,
  primaryCost,
  splitModelKey,
  tokenSum,
  useBudgets,
  useCostBreakdown,
  useCostFacet,
  useCostLines,
  useCostSeries,
  useCostSummary,
  useMemberTeams,
  useOverview,
  usePreviousSummary,
  useSetMemberTeam,
  type BreakdownItem,
  type CostDrill,
  type CostGroup,
  type CostGroupBy,
  type CostSeries,
  type CostSummary,
  type Granularity,
  type SplitDimension,
  type UsageFilters,
  type UsageSource,
} from "../api";

type Param =
  | "range"
  | "every"
  | "tz"
  | "agent"
  | "source"
  | "assistants"
  | "provider"
  | "model"
  | "split"
  | "group"
  | "key"
  | "mine"
  | "team"
  | "person";

const DEFAULTS: Record<Param, string> = {
  range: "30d",
  every: "",
  tz: "UTC",
  agent: "",
  source: "",
  assistants: "",
  provider: "",
  model: "",
  split: "team",
  group: "model",
  key: "",
  mine: "",
  team: "",
  person: "",
};

const RANGES = [
  { value: "7d", label: "Last 7 days" },
  { value: "30d", label: "Last 30 days" },
  { value: "90d", label: "Last 90 days" },
  { value: "180d", label: "Last 6 months" },
  { value: "365d", label: "Last 12 months" },
];

const GRANULARITY_LABEL: Record<Granularity, string> = { day: "Day", week: "Week", month: "Month" };

const GROUP_LABEL: Record<CostGroupBy, string> = {
  model: "Model",
  agent: "Agent",
  team: "Team",
  person: "Person",
  provider: "Provider",
  source: "Source",
};

const SPLIT_LABEL: Record<SplitDimension | "total", string> = {
  total: "Total",
  team: "Team",
  person: "Person",
  agent: "Agent",
  model: "Model",
  provider: "Provider",
  source: "Source",
};

/** Distinct series colours that hold up across themes; folded groups are muted. */
const PALETTE = [
  "var(--series-1)",
  "var(--series-2)",
  "#d99a1e",
  "#1f9e89",
  "#7c5cd6",
  "var(--series-3)",
];

type SetFn = ReturnType<typeof useSearchState<Param>>[1];
type Label = (dimension: CostGroupBy, key: string) => string;

/** Display names for breakdown keys: agents from the registry, people from the directory. */
function useLabels(names: Map<string, string> | undefined): Label {
  const person = usePeopleDirectory();
  return (dimension, key) => {
    if (key === OTHER_GROUP) return "Other";
    if (dimension === "source") return SOURCE_LABEL[key as UsageSource] ?? key;
    if (dimension === "agent")
      return !key || key === UNATTRIBUTED
        ? "Imported sessions (no agent)"
        : (names?.get(key) ?? "Unknown agent");
    if (dimension === "team") return !key || key === UNASSIGNED_TEAM ? "Unassigned" : key;
    if (dimension === "person")
      return !key || key === UNATTRIBUTED ? "No person (service calls)" : person(key);
    return key;
  };
}

function amountOf(group: Pick<CostGroup, "costs">): number {
  return Number(primaryCost(group.costs).amount ?? 0);
}

const SHORT_DAY = new Intl.DateTimeFormat(undefined, {
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});
const MONTH = new Intl.DateTimeFormat(undefined, {
  month: "short",
  year: "numeric",
  timeZone: "UTC",
});

function periodLabel(period: string, granularity: Granularity): string {
  const date = new Date(`${period}T00:00:00Z`);
  if (granularity === "month") return MONTH.format(date);
  return granularity === "week" ? `Week of ${SHORT_DAY.format(date)}` : SHORT_DAY.format(date);
}

export function UsagePage() {
  const [s, set] = useSearchState(DEFAULTS);
  const canPeople = useCan("finops.people.read");
  const filters: UsageFilters = {
    range: s.range,
    agent: s.agent,
    source: s.source,
    assistantsOnly: s.assistants === "1",
    provider: s.provider,
    model: s.model,
    group: (s.group as CostGroupBy) || "model",
    mine: s.mine === "1",
    team: s.team,
    person: canPeople ? s.person : "",
  };
  const granularity = (s.every as Granularity) || defaultGranularity(s.range);
  const summary = useCostSummary(filters);
  const providers = useCostFacet(s.range, "provider");
  const models = useCostFacet(s.range, "model");
  const canReadAgents = useCan("registry.agents.read");
  const names = useAgentNames(canReadAgents);
  const assistants = useOrgAgents({ ...ALL_AGENTS, kind: "assistant" }, canReadAgents);
  const attributedNames = new Map(names.data);
  for (const assistant of assistants.data?.items ?? [])
    attributedNames.set(assistant.id, assistant.name);
  const canRunImports = useCan("ingestion.imports.run");
  const ingestion = useModuleState("ingestion");
  const local = browserTimeZone();

  return (
    <PageFrame title="Usage & cost">
      <PageHeader
        eyebrow="FinOps"
        title="Usage & cost"
        description="Where your organization's AI spend goes: by team, person, agent and model, over time. Estimates from versioned price tables, not invoices."
        actions={canRunImports && ingestion === "available" ? <ImportButton /> : null}
      />
      <div role="search" aria-label="Filter usage" className="flex flex-wrap items-center gap-2">
        <FilterSelect
          label="Date"
          value={s.range}
          allLabel={null}
          defaultValue={DEFAULTS.range}
          onChange={(range) => set({ range, every: "" })}
          options={RANGES}
        />
        <Segmented
          label="Interval"
          value={granularity}
          onChange={(every) => set({ every })}
          items={(Object.keys(GRANULARITY_LABEL) as Granularity[]).map((g) => ({
            value: g,
            label: GRANULARITY_LABEL[g],
          }))}
        />
        <FilterSelect
          label="Time zone"
          value={s.tz}
          allLabel={null}
          defaultValue={DEFAULTS.tz}
          onChange={(tz) => set({ tz })}
          options={[
            { value: "UTC", label: "UTC" },
            ...(local !== "UTC"
              ? [{ value: local, label: `${local} (${timeZoneLabel(local)})` }]
              : []),
          ]}
        />
        <FilterSelect
          label="Agent"
          value={s.agent}
          onChange={(agent) => set({ agent })}
          options={[...attributedNames]
            .sort((a, b) => a[1].localeCompare(b[1]))
            .map(([value, label]) => ({ value, label }))}
        />
        <FilterSelect
          label="Usage type"
          value={s.assistants}
          onChange={(assistants) =>
            set({ assistants, source: "", agent: "", group: assistants ? "source" : "", key: "" })
          }
          options={[{ value: "1", label: "AI assistants" }]}
        />
        <FilterSelect
          label={filters.assistantsOnly ? "Tool" : "Source"}
          value={s.source}
          icon={<ProviderIcon provider={providerForSource(s.source)} decorative />}
          onChange={(source) => set({ source })}
          options={SOURCES.filter((key) => !filters.assistantsOnly || key !== "native").map(
            (key) => ({ value: key, label: SOURCE_LABEL[key] }),
          )}
        />
        <FilterSelect
          label="Provider"
          value={s.provider}
          onChange={(provider) => set({ provider })}
          options={(providers.data ?? []).map((p) => ({ value: p, label: p }))}
        />
        <FilterSelect
          label="Model"
          value={s.model}
          onChange={(model) => set({ model })}
          options={(models.data ?? []).map((m) => ({ value: m, label: m }))}
        />
        <label
          htmlFor="usage-only-mine"
          className={cn(
            "inline-flex h-[34px] cursor-pointer items-center gap-2 rounded-md border px-2.5 text-sm whitespace-nowrap",
            filters.mine
              ? "border-accent bg-accent-soft text-fg"
              : "border-line bg-surface text-fg-2",
          )}
        >
          <Checkbox
            id="usage-only-mine"
            checked={filters.mine}
            onChange={(e) => set({ mine: e.target.checked ? "1" : "", key: "" })}
          />
          Only my activity
        </label>
      </div>
      <QueryView
        query={summary}
        moduleName="FinOps"
        loading={<LoadingState label="Loading usage" rows={8} />}
      >
        {(data) => (
          <UsageBody
            data={data}
            filters={filters}
            granularity={granularity}
            names={attributedNames}
            canPeople={canPeople}
            s={s}
            set={set}
          />
        )}
      </QueryView>
    </PageFrame>
  );
}

function ImportButton() {
  const sources = useSources();
  const start = useStartImport();
  const toast = useToast();
  const items = sources.data?.items ?? [];
  const busy = items.some(isBusy);
  const ready = items.filter((x) => x.enabled && x.kind !== "normalized_batch" && !isBusy(x));
  if (!ready.length && !busy) return null;
  return (
    <Button
      variant="primary"
      icon={<RefreshCw aria-hidden="true" />}
      loading={start.isPending || busy}
      onClick={async () => {
        try {
          for (const source of ready)
            await start.mutateAsync({ sourceId: source.id, mode: "incremental" });
          toast.success("Import started. New sessions appear here when it finishes.");
        } catch (e) {
          toast.error(errorMessage(e));
        }
      }}
    >
      {busy ? "Importing…" : "Import sessions"}
    </Button>
  );
}

function UsageBody({
  data,
  filters,
  granularity,
  names,
  canPeople,
  s,
  set,
}: {
  data: CostSummary;
  filters: UsageFilters;
  granularity: Granularity;
  names: Map<string, string> | undefined;
  canPeople: boolean;
  s: Record<Param, string>;
  set: SetFn;
}) {
  const observability = useModuleState("observability");
  const canObserve = useCan("observability.read");
  const canBudgets = useCan("finops.budget.read");
  const label = useLabels(names);
  // Run telemetry is not attributed to people, so it is left out of person and "my" views.
  const scoped =
    filters.mine || filters.assistantsOnly || Boolean(filters.person) || Boolean(filters.team);
  const overview = useOverview(filters, observability === "available" && canObserve && !scoped);
  const previous = usePreviousSummary(filters);
  // Splitting by the dimension already in scope shows one series; go one level deeper instead.
  const requested = s.split === "person" && !canPeople ? "team" : s.split;
  const inScope = filters.person ? ["team", "person"] : filters.team ? ["team"] : [];
  const splitKey = (
    inScope.includes(requested)
      ? filters.person
        ? "model"
        : canPeople
          ? "person"
          : "agent"
      : requested
  ) as SplitDimension | "total";
  const split = splitKey === "total" ? null : splitKey;
  const series = useCostSeries(filters, granularity, split);
  const groups = (["team", "person", "agent", "model", "provider", "source"] as const).filter(
    (g) => g !== "person" || canPeople,
  );
  const tableGroup = groups.includes(filters.group as (typeof groups)[number])
    ? filters.group
    : "model";
  const breakdown = useCostBreakdown(filters, tableGroup);
  const t = data.totals;
  const cost = primaryCost(t.costs);
  const pricedShare = t.records
    ? (t.estimated_records + t.provider_reported_records) / t.records
    : 1;
  const prior = previous.data ? primaryCost(previous.data.totals.costs) : null;
  const priorAmount = Number(prior?.amount ?? 0);
  const delta =
    cost.amount !== null && prior?.amount && priorAmount > 0 && prior.currency === cost.currency
      ? {
          percent: ((Number(cost.amount) - priorAmount) / priorAmount) * 100,
          label: "vs previous period",
          tone: "neutral" as const,
        }
      : undefined;
  const trend = useMemo(() => {
    const d = series.data;
    if (!d) return undefined;
    return d.periods.map((_, i) =>
      [...d.series, ...(d.other ? [d.other] : [])].reduce(
        (sum, g) => sum + Number(g.points[i]?.amount ?? 0),
        0,
      ),
    );
  }, [series.data]);
  const o = scoped ? undefined : overview.data;
  const telemetry = filters.mine
    ? "Not shown for only my activity"
    : filters.assistantsOnly
      ? "Not shown for assistant-only usage"
      : scoped
        ? "Not shown for a team or person"
        : overview.isError
          ? "Run telemetry unavailable"
          : observability !== "available" || !canObserve
            ? "Needs Observability"
            : "Loading run telemetry";
  const silent = o?.sources.filter((x) => x.state === "no_telemetry").length ?? 0;
  const claude = o?.sources.find((x) => x.source === "claude_code");
  const drill: CostDrill = { day: null, group: s.key ? tableGroup : null, key: s.key || null };

  return (
    <>
      <PartialDataBanner freshness={data.freshness} />
      <ScopeTrail filters={filters} label={label} set={set} />
      <StatGrid label="Usage totals">
        <Stat
          label="Estimated cost"
          value={cost.amount === null ? "—" : formatMoney(cost.amount, cost.currency)}
          unit={cost.currency}
          delta={delta}
          sparkline={trend}
          detail={
            t.records
              ? `${formatPercent(pricedShare, 0)} of records priced${
                  cost.others ? ` · +${cost.others} other currencies` : ""
                } · not an invoice`
              : "No usage in this period"
          }
        />
        <Stat
          label="Tokens"
          value={formatCompact(tokenSum(t.tokens))}
          detail={`${formatCompact(t.tokens.cache_read)} cache read · ${formatCompact(t.tokens.output)} output`}
        />
        <Stat
          label="Runs & sessions"
          value={o ? formatCount(o.runs.runs + o.sessions.sessions) : "—"}
          detail={
            o
              ? `${formatCount(o.runs.runs)} native · ${formatCount(o.sessions.sessions)} imported`
              : telemetry
          }
        />
        <Stat
          label="Success rate"
          value={o?.runs.success_rate == null ? "—" : formatPercent(Number(o.runs.success_rate))}
          detail={
            o ? `${formatCount(o.runs.success_rate_denominator)} finished native runs` : telemetry
          }
        />
        <Stat
          label="p95 latency"
          value={o?.runs.p95_latency_ms == null ? "—" : formatDuration(o.runs.p95_latency_ms)}
          detail={
            o
              ? silent
                ? `${silent} ${silent === 1 ? "source" : "sources"} without telemetry`
                : "All sources reporting"
              : telemetry
          }
        />
      </StatGrid>
      <FreshnessLine
        freshness={data.freshness}
        timeZone="UTC"
        extra={
          claude?.last_received_at
            ? `Claude Code data received ${formatRelative(claude.last_received_at)}`
            : undefined
        }
      />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <Panel aria-labelledby="spend-trend">
          <PanelHeader
            id="spend-trend"
            title={`Spend over time${split ? ` by ${SPLIT_LABEL[split].toLowerCase()}` : ""}`}
            subtitle={
              series.data
                ? `${series.data.currency ?? cost.currency} · UTC ${granularity}s${
                    series.data.other_groups
                      ? ` · top ${series.data.series.length}, ${series.data.other_groups} more in Other`
                      : ""
                  }`
                : `UTC ${granularity}s`
            }
            actions={
              <Segmented
                label="Split spend by"
                value={splitKey}
                onChange={(next) => set({ split: next })}
                items={(["total", ...groups.filter((g) => g !== "provider")] as const).map((g) => ({
                  value: g,
                  label: SPLIT_LABEL[g],
                }))}
              />
            }
          />
          <div className="p-4">
            <QueryView
              query={series}
              moduleName="FinOps"
              compact
              loading={<LoadingState rows={6} />}
              isEmpty={(d) => d.series.length === 0}
              empty={
                <EmptyState title="No usage in this period" compact>
                  Change the date range or filters.
                </EmptyState>
              }
            >
              {(d) => <SpendChart data={d} split={split} label={label} />}
            </QueryView>
          </div>
        </Panel>
        {canBudgets ? <BudgetsSummary /> : null}
      </div>
      <SpendExplorer filters={filters} canPeople={canPeople} label={label} set={set} />
      {drill.key ? (
        <CostLinesPanel
          filters={{ ...filters }}
          drill={drill}
          title={label(tableGroup, drill.key)}
          timeZone={s.tz}
          names={names}
          onClose={() => set({ key: "" })}
        />
      ) : null}
      <Panel aria-labelledby="breakdown">
        <PanelHeader
          id="breakdown"
          title="Token and cost detail"
          subtitle="Tokens and estimated cost per group · select a row to open its cost lines"
          actions={
            <Segmented
              label="Group by"
              value={tableGroup}
              onChange={(group) => set({ group, key: "" })}
              items={groups.map((g) => ({ value: g, label: GROUP_LABEL[g] }))}
            />
          }
        />
        <QueryView
          query={breakdown}
          moduleName="FinOps"
          compact
          loading={<LoadingState rows={5} />}
          isEmpty={(d) => d.items.length === 0}
          empty={
            <EmptyState title="No usage in this period" compact>
              Change the date range or filters.
            </EmptyState>
          }
        >
          {(d) => (
            <BreakdownTable
              items={d.items}
              group={tableGroup}
              label={label}
              selected={s.key}
              onSelect={(key) => set({ key: s.key === key ? "" : key })}
            />
          )}
        </QueryView>
        <PanelFooter>
          {data.notice} Token counts are exact. <SimulatedTag /> rows used the deterministic local
          provider. Known models are priced at public API list prices until you add your own price
          version; other models are unpriced.
        </PanelFooter>
      </Panel>
    </>
  );
}

/** Organization › team › person: the drill-down scope, which also filters the whole page. */
function ScopeTrail({ filters, label, set }: { filters: UsageFilters; label: Label; set: SetFn }) {
  const { me } = useSession();
  const org = me?.tenant?.name ?? "Organization";
  const crumbs: { key: string; text: string; onClick?: () => void }[] = [
    {
      key: "org",
      text: org,
      onClick: filters.team || filters.person ? () => set({ team: "", person: "" }) : undefined,
    },
  ];
  if (filters.team)
    crumbs.push({
      key: "team",
      text: label("team", filters.team),
      onClick: filters.person ? () => set({ person: "" }) : undefined,
    });
  if (filters.person) crumbs.push({ key: "person", text: label("person", filters.person) });
  return (
    <nav aria-label="Spend scope" className="flex flex-wrap items-center gap-1 text-sm">
      {crumbs.map((crumb, i) => (
        <span key={crumb.key} className="inline-flex items-center gap-1">
          {i > 0 ? <ChevronRight aria-hidden="true" className="size-3.5 text-muted" /> : null}
          {crumb.onClick ? (
            <button
              type="button"
              onClick={crumb.onClick}
              className="font-medium text-accent-text hover:underline"
            >
              {crumb.text}
            </button>
          ) : (
            <span aria-current="location" className="font-semibold">
              {crumb.text}
            </span>
          )}
        </span>
      ))}
      {filters.team || filters.person ? (
        <IconButton
          label="Back to the whole organization"
          onClick={() => set({ team: "", person: "" })}
        >
          <X aria-hidden="true" />
        </IconButton>
      ) : null}
    </nav>
  );
}

function SpendChart({
  data,
  split,
  label,
}: {
  data: CostSeries;
  split: SplitDimension | null;
  label: Label;
}) {
  const groups = [...data.series, ...(data.other ? [data.other] : [])];
  const series: TimeSeriesSeries[] = groups.map((g, i) => ({
    key: g.key,
    label: split ? label(split, g.key) : "Priced spend",
    color:
      g.key === OTHER_GROUP && data.other === g
        ? "var(--muted)"
        : (PALETTE[i % PALETTE.length] ?? "var(--accent)"),
  }));
  const points = data.periods.map((period, i) => ({
    label: periodLabel(period, data.granularity),
    values: Object.fromEntries(groups.map((g) => [g.key, Number(g.points[i]?.amount ?? 0)])),
  }));
  const currency = data.currency ?? "USD";
  return (
    <>
      <TimeSeriesChart
        label={split ? `Spend over time by ${SPLIT_LABEL[split].toLowerCase()}` : "Spend over time"}
        points={points}
        series={series}
        variant={split ? "stacked" : "area"}
        formatValue={(v) => formatMoney(v.toFixed(2), currency)}
      />
      {data.other_currency_records ? (
        <p className="mt-2 text-xs text-muted">
          {formatCount(data.other_currency_records)} records priced in other currencies are not in
          this chart.
        </p>
      ) : null}
    </>
  );
}

interface SpendRow {
  key: string;
  label: string;
  detail?: string;
  group: CostGroup;
}

/** Ranked spend with share of the scope total; rows drill further when `onSelect` is set. */
function SpendList({
  title,
  rows,
  onSelect,
  canSelect = () => true,
  empty,
}: {
  title: string;
  rows: SpendRow[];
  onSelect?: (key: string) => void;
  canSelect?: (key: string) => boolean;
  empty: string;
}) {
  const total = rows.reduce((sum, r) => sum + amountOf(r.group), 0);
  const max = Math.max(0, ...rows.map((r) => amountOf(r.group)));
  if (!rows.length) return <EmptyState title={empty} compact />;
  return (
    <ol aria-label={title} className="divide-y divide-line">
      {rows.map((row, i) => {
        const cost = primaryCost(row.group.costs);
        const amount = amountOf(row.group);
        const name = (
          <span className="min-w-0">
            <span className="block truncate font-medium">{row.label}</span>
            {row.detail ? (
              <span className="block truncate text-xs text-muted">{row.detail}</span>
            ) : null}
          </span>
        );
        return (
          <li key={row.key} className="px-4 py-3">
            <div className="grid grid-cols-[1.2rem_minmax(0,1fr)_auto] items-center gap-x-2.5 gap-y-1.5">
              <span aria-hidden="true" className="text-xs text-muted tabular-nums">
                {i + 1}
              </span>
              {onSelect && canSelect(row.key) ? (
                <button
                  type="button"
                  onClick={() => onSelect(row.key)}
                  className="group flex min-w-0 items-center gap-1 text-left hover:text-accent-text"
                >
                  {name}
                  <ChevronRight
                    aria-hidden="true"
                    className="size-3.5 shrink-0 text-muted group-hover:text-accent-text"
                  />
                </button>
              ) : (
                name
              )}
              <span className="text-right">
                <CostValue
                  cost={cost.amount}
                  currency={cost.currency}
                  status={groupPricing(row.group)}
                  unmeteredLabel="Unpriced"
                />
                <span className="block text-xs text-muted tabular-nums">
                  {total > 0 ? formatPercent(amount / total, 0) : "—"} of spend
                </span>
              </span>
              <span
                aria-hidden="true"
                className="col-span-2 col-start-2 h-1 overflow-hidden rounded-full bg-neutral-bg"
              >
                <span
                  className="block h-full rounded-full bg-accent"
                  style={{ width: `${max > 0 ? (Math.max(0, amount) / max) * 100 : 0}%` }}
                />
              </span>
            </div>
          </li>
        );
      })}
    </ol>
  );
}

/** "Mostly X (62%)": the largest sub-group of a breakdown item. */
function leader(item: BreakdownItem, dimension: CostGroupBy, label: Label): string | undefined {
  const top = [...(item.splits ?? [])].sort((a, b) => amountOf(b) - amountOf(a))[0];
  if (!top) return undefined;
  const whole = amountOf(item);
  const share = whole > 0 ? ` · ${formatPercent(amountOf(top) / whole, 0)}` : "";
  const prefix = dimension === "person" ? "Top spender" : "Mostly";
  const count = item.splits?.length ?? 0;
  const noun = { person: "people", model: "models", agent: "agents" }[
    dimension as "person" | "model" | "agent"
  ];
  return `${prefix}: ${label(dimension, top.key)}${share}${count > 1 && noun ? ` · ${count} ${noun}` : ""}`;
}

function ExplorerColumn({
  title,
  subtitle,
  query,
  children,
}: {
  title: string;
  subtitle: string;
  query: ReturnType<typeof useCostBreakdown>;
  children: (items: BreakdownItem[]) => ReactNode;
}) {
  return (
    <div className="min-w-0">
      <div className="border-b border-line px-4 py-2.5">
        <h3 className="text-sm font-semibold">{title}</h3>
        <p className="text-xs text-muted">{subtitle}</p>
      </div>
      <QueryView query={query} moduleName="FinOps" compact loading={<LoadingState rows={4} />}>
        {(d) => children(d.items)}
      </QueryView>
    </div>
  );
}

/** Drill-down: teams → people → agents and models, with who leads each group. */
function SpendExplorer({
  filters,
  canPeople,
  label,
  set,
}: {
  filters: UsageFilters;
  canPeople: boolean;
  label: Label;
  set: SetFn;
}) {
  const level = filters.person ? "person" : filters.team ? "team" : "org";
  const scope =
    level === "person" ? label("person", filters.person ?? "") : label("team", filters.team ?? "");
  const primary: CostGroupBy =
    level === "org"
      ? "team"
      : level === "team" && canPeople
        ? "person"
        : filters.assistantsOnly
          ? "source"
          : "agent";
  const primarySplit: SplitDimension =
    filters.assistantsOnly && primary !== "source"
      ? "source"
      : primary === "team" && canPeople
        ? "person"
        : "model";
  const secondary: CostGroupBy =
    level === "org"
      ? canPeople
        ? "person"
        : filters.assistantsOnly
          ? "source"
          : "agent"
      : filters.assistantsOnly && primary !== "source"
        ? "source"
        : "model";
  const secondarySplit: SplitDimension = filters.assistantsOnly
    ? secondary === "source"
      ? "model"
      : "source"
    : secondary === "model"
      ? "agent"
      : "model";
  const first = useCostBreakdown(filters, primary, true, primarySplit);
  const second = useCostBreakdown(filters, secondary, true, secondarySplit);
  const select = (dimension: CostGroupBy) => (key: string) => {
    if (dimension === "team") set({ team: key, person: "", key: "" });
    else if (dimension === "person") set({ person: key, key: "" });
    else if (dimension === "agent") set({ agent: key, key: "" });
    else if (dimension === "source") set({ source: key, key: "" });
    else if (dimension === "model") {
      const { provider, model } = splitModelKey(key);
      set({ model, provider: provider ?? "", key: "" });
    }
  };
  const drillable = (dimension: CostGroupBy, key: string) =>
    !(dimension === "agent" && (!key || key === UNATTRIBUTED)) &&
    !(dimension === "person" && key === UNATTRIBUTED);
  const rows = (items: BreakdownItem[], dimension: CostGroupBy, split: SplitDimension) =>
    [...items]
      .sort((a, b) => amountOf(b) - amountOf(a) || b.records - a.records)
      .slice(0, 8)
      .map((item) => ({
        key: item.key,
        label: label(dimension, item.key),
        detail: leader(item, split, label),
        group: item,
      }));
  const heading: Record<CostGroupBy, string> = {
    team: "Teams",
    person: level === "org" ? "Top spenders" : `People in ${scope}`,
    agent: level === "org" ? "Top agents" : `Agents used by ${scope}`,
    model: `Models used by ${scope}`,
    provider: "Providers",
    source: filters.assistantsOnly ? "Assistant tools" : "Sources",
  };
  const list = (dimension: CostGroupBy, split: SplitDimension, items: BreakdownItem[]) => {
    const r = rows(items, dimension, split);
    const canDrill =
      dimension === "team" ||
      dimension === "person" ||
      dimension === "agent" ||
      dimension === "source" ||
      dimension === "model";
    return (
      <SpendList
        title={heading[dimension]}
        rows={r}
        empty="No usage in this period"
        onSelect={canDrill ? select(dimension) : undefined}
        canSelect={(key) => drillable(dimension, key)}
      />
    );
  };
  return (
    <Panel aria-labelledby="spend-explorer">
      <PanelHeader
        id="spend-explorer"
        title={level === "org" ? "Who spends and on what" : `Inside ${scope}`}
        subtitle={
          filters.assistantsOnly
            ? "Select a team or person to see which AI assistants they use."
            : level === "org"
              ? canPeople
                ? "Select a team to see its people, then a person to see their agents and models"
                : "Select a team to see its agents and models"
              : level === "team"
                ? canPeople
                  ? "Select a person to see what they use"
                  : "Agents and models this team uses"
                : "Agents and models this person uses"
        }
        actions={level === "person" ? <PersonTeam userId={filters.person ?? ""} /> : null}
      />
      <div className="grid divide-y divide-line md:grid-cols-2 md:divide-x md:divide-y-0">
        <ExplorerColumn
          title={heading[primary]}
          subtitle={
            primary === "team" ? "Agent allocation, else the person's team" : "Highest spend first"
          }
          query={first}
        >
          {(items) => list(primary, primarySplit, items)}
        </ExplorerColumn>
        <ExplorerColumn title={heading[secondary]} subtitle="Highest spend first" query={second}>
          {(items) => list(secondary, secondarySplit, items)}
        </ExplorerColumn>
      </div>
      {canPeople ? null : (
        <PanelFooter>Spend per person is visible to workspace admins.</PanelFooter>
      )}
    </Panel>
  );
}

/** The team a person's unallocated usage is charged to; admins can change it. */
function PersonTeam({ userId }: { userId: string }) {
  const canWrite = useCan("finops.allocation.write");
  const teams = useMemberTeams();
  const setTeam = useSetMemberTeam();
  const toast = useToast();
  const [editing, setEditing] = useState(false);
  const [value, setValue] = useState("");
  const current = teams.data?.items.find((m) => m.user_id === userId)?.team ?? null;
  if (!editing)
    return (
      <span className="inline-flex items-center gap-2 text-sm text-fg-2">
        Team: <span className="font-medium text-fg">{current ?? "Unassigned"}</span>
        {canWrite ? (
          <Button
            size="sm"
            onClick={() => {
              setValue(current ?? "");
              setEditing(true);
            }}
          >
            Change
          </Button>
        ) : null}
      </span>
    );
  return (
    <form
      className="flex items-center gap-2"
      onSubmit={async (e) => {
        e.preventDefault();
        try {
          await setTeam.mutateAsync({ userId, team: value.trim() || null });
          toast.success("Team updated. Spend without an agent allocation follows the person.");
          setEditing(false);
        } catch (err) {
          toast.error(errorMessage(err));
        }
      }}
    >
      <TextInput
        aria-label="Team"
        value={value}
        maxLength={80}
        onChange={(e) => setValue(e.target.value)}
        className="h-8 w-40"
      />
      <Button size="sm" variant="primary" type="submit" loading={setTeam.isPending}>
        Save
      </Button>
      <Button size="sm" type="button" onClick={() => setEditing(false)}>
        Cancel
      </Button>
    </form>
  );
}

function BreakdownTable({
  items,
  group,
  label: labelOf,
  selected,
  onSelect,
}: {
  items: CostGroup[];
  group: CostGroupBy;
  label: Label;
  selected: string;
  onSelect: (key: string) => void;
}) {
  return (
    <Table label={`Cost by ${GROUP_LABEL[group]}`}>
      <thead>
        <tr>
          <TH>{GROUP_LABEL[group]}</TH>
          <TH align="right" className="hidden md:table-cell">
            Records
          </TH>
          <TH align="right" className="hidden sm:table-cell">
            Uncached input
          </TH>
          <TH align="right" className="hidden lg:table-cell">
            Cache read
          </TH>
          <TH align="right" className="hidden lg:table-cell">
            Cache write
          </TH>
          <TH align="right" className="hidden sm:table-cell">
            Output
          </TH>
          <TH className="hidden md:table-cell">Pricing</TH>
          <TH align="right">Est. cost</TH>
        </tr>
      </thead>
      <tbody>
        {items.map((row) => {
          const label = labelOf(group, row.key);
          const drillable = Boolean(row.key) && !(group === "agent" && row.key === UNATTRIBUTED);
          const provider =
            group === "source"
              ? providerForSource(row.key)
              : group === "provider"
                ? providerForRegistry(row.key)
                : group === "model"
                  ? providerForModel(row.key)
                  : null;
          const status = groupPricing(row);
          const cost = primaryCost(row.costs);
          return (
            <TR
              key={row.key || "none"}
              aria-selected={(row.key && selected === row.key) || undefined}
            >
              <TD>
                {drillable ? (
                  <button
                    type="button"
                    className="inline-flex items-center gap-1.5 text-left font-medium text-fg hover:underline"
                    onClick={() => onSelect(row.key)}
                    aria-pressed={selected === row.key}
                  >
                    {provider ? (
                      <ProviderIcon provider={provider} className="shrink-0" decorative />
                    ) : null}
                    {group === "model" ? (
                      <span className="code text-[12.5px]">{label}</span>
                    ) : (
                      label
                    )}
                  </button>
                ) : (
                  <span className="text-fg-2">{label}</span>
                )}
              </TD>
              <TD align="right" className="num hidden md:table-cell">
                {formatCount(row.records)}
              </TD>
              <TD align="right" className="num hidden sm:table-cell">
                {formatCount(row.tokens.input_uncached)}
              </TD>
              <TD align="right" className="num hidden lg:table-cell">
                {formatCount(row.tokens.cache_read)}
              </TD>
              <TD align="right" className="num hidden lg:table-cell">
                {formatCount(row.tokens.cache_write)}
              </TD>
              <TD align="right" className="num hidden sm:table-cell">
                {formatCount(row.tokens.output)}
              </TD>
              <TD className="hidden md:table-cell">
                <PricingBadge status={status} rateVersion={null} />
              </TD>
              <TD align="right">
                <CostValue
                  cost={cost.amount}
                  currency={cost.currency}
                  status={status}
                  unmeteredLabel="Unpriced"
                />
              </TD>
            </TR>
          );
        })}
      </tbody>
    </Table>
  );
}

function BudgetsSummary() {
  const budgets = useBudgets();
  return (
    <Panel aria-labelledby="budgets-summary">
      <PanelHeader
        id="budgets-summary"
        title="Budgets this month"
        actions={
          <Link to="/budgets" className="text-sm text-accent-text hover:underline">
            Manage
          </Link>
        }
      />
      {budgets.isPending ? (
        <LoadingState rows={4} />
      ) : budgets.isError ? (
        <RequestError
          error={budgets.error}
          moduleName="FinOps"
          compact
          onRetry={() => void budgets.refetch()}
        />
      ) : budgets.data.items.length === 0 ? (
        <EmptyState title="No budgets" compact />
      ) : (
        <ul className="flex flex-col gap-3.5 p-4">
          {budgets.data.items.map((b) => (
            <li key={b.id}>
              <div className="mb-1.5 flex items-baseline gap-2 text-sm">
                <span className="font-medium">{b.name}</span>
                <span className="num ml-auto text-fg-2">
                  {formatMoney(b.current.spend, b.currency)} /{" "}
                  {formatMoney(b.monthly_limit, b.currency)}
                </span>
              </div>
              <ProgressBar
                value={Number(b.current.spend)}
                max={Number(b.monthly_limit)}
                label={`${b.name} budget used`}
                hot={b.current.crossed_thresholds.some((x) => x >= 80)}
              />
            </li>
          ))}
          <li className="text-xs text-muted">
            <StatusPill tone="neutral">Advisory</StatusPill> Budgets warn; they don't stop runs.
          </li>
        </ul>
      )}
    </Panel>
  );
}

function CostLinesPanel({
  filters,
  drill,
  title,
  timeZone,
  names,
  onClose,
}: {
  filters: UsageFilters;
  drill: CostDrill;
  title: string;
  timeZone: string;
  names: Map<string, string> | undefined;
  onClose: () => void;
}) {
  const { cursor, hasPrevious, next, previous } = useCursor();
  const lines = useCostLines(filters, drill, cursor);
  return (
    <Panel aria-labelledby="cost-lines">
      <PanelHeader
        id="cost-lines"
        title={`Cost lines · ${title}`}
        subtitle={`Times in ${timeZoneLabel(timeZone)}`}
        actions={
          <IconButton label="Close cost lines" onClick={onClose}>
            <X aria-hidden="true" />
          </IconButton>
        }
      />
      <QueryView
        query={lines}
        moduleName="FinOps"
        compact
        loading={<LoadingState rows={4} />}
        isEmpty={(d) => d.items.length === 0}
        empty={<EmptyState title="No cost lines" compact />}
      >
        {(data) => (
          <>
            <Table label="Cost lines">
              <thead>
                <tr>
                  <TH>Time</TH>
                  <TH>Source</TH>
                  <TH className="hidden md:table-cell">Agent</TH>
                  <TH className="hidden md:table-cell">Model</TH>
                  <TH align="right" className="hidden lg:table-cell">
                    Tokens
                  </TH>
                  <TH className="hidden lg:table-cell">Basis</TH>
                  <TH align="right">Est. cost</TH>
                </tr>
              </thead>
              <tbody>
                {data.items.map((line) => {
                  const tk = line.tokens;
                  const tokens =
                    (tk.input_uncached ?? 0) +
                    (tk.cache_read ?? 0) +
                    (tk.cache_write ?? 0) +
                    (tk.output ?? 0);
                  return (
                    <TR key={line.usage_id}>
                      <TD className="whitespace-nowrap">
                        {formatDateTime(line.occurred_at, timeZone)}
                      </TD>
                      <TD>{SOURCE_LABEL[line.source_kind as UsageSource] ?? line.source_kind}</TD>
                      <TD className="hidden md:table-cell">
                        {line.agent_id ? (
                          <Link to={`/registry/${line.agent_id}`} className="hover:underline">
                            {names?.get(line.agent_id) ?? "Agent"}
                            {line.agent_version ? ` · v${line.agent_version}` : ""}
                          </Link>
                        ) : (
                          <span className="text-muted">—</span>
                        )}
                      </TD>
                      <TD className="code hidden text-xs md:table-cell">{line.model}</TD>
                      <TD align="right" className="num hidden lg:table-cell">
                        {formatCount(tokens)}
                      </TD>
                      <TD className="hidden text-xs lg:table-cell">
                        {BASIS_LABEL[line.basis]}
                        {line.rate_version ? (
                          <span className="code block text-muted">{line.rate_version}</span>
                        ) : null}
                      </TD>
                      <TD align="right">
                        <CostValue
                          cost={line.amount}
                          currency={line.currency ?? "USD"}
                          status={linePricing(line)}
                          precise
                          unmeteredLabel="Unpriced"
                        />
                      </TD>
                    </TR>
                  );
                })}
              </tbody>
            </Table>
            <Pagination
              summary="Cost lines, newest first"
              hasPrevious={hasPrevious}
              nextCursor={data.next_cursor}
              onPrevious={previous}
              onNext={next}
            />
          </>
        )}
      </QueryView>
    </Panel>
  );
}
