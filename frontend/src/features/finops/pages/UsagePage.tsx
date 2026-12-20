import { RefreshCw, X } from "lucide-react";
import { useMemo } from "react";
import { Link } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { CostValue, PricingBadge } from "@/components/domain/Cost";
import { ProviderIcon } from "@/components/domain/ProviderIcon";
import { SimulatedTag, StatusPill } from "@/components/ui/Badge";
import { StackedBarChart, type ChartBucket } from "@/components/ui/BarChart";
import { Button, IconButton } from "@/components/ui/Button";
import { cn } from "@/components/ui/cn";
import { Checkbox, FilterSelect } from "@/components/ui/Form";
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
import { useToast } from "@/components/ui/Toast";
import { errorMessage } from "@/lib/api/errors";
import { useCan, useModuleState } from "@/lib/capabilities/CapabilitiesProvider";
import {
  browserTimeZone,
  formatCompact,
  formatCount,
  formatDateTime,
  formatDay,
  formatDuration,
  formatMoney,
  formatPercent,
  formatRelative,
  timeZoneLabel,
} from "@/lib/format";
import { useCursor, useSearchState } from "@/lib/hooks/useSearchState";
import { providerForModel, providerForRegistry, providerForSource } from "@/lib/providers";
import { isBusy, useSources, useStartImport } from "@/features/ingestion/api";
import { useAgentNames } from "@/features/registry/api";
import {
  BASIS_LABEL,
  SOURCE_LABEL,
  SOURCES,
  groupPricing,
  linePricing,
  primaryCost,
  tokenSum,
  useBudgets,
  useCostBreakdown,
  useCostFacet,
  useCostLines,
  useCostSummary,
  useDailyCost,
  useOverview,
  type CostDrill,
  type CostGroup,
  type CostGroupBy,
  type CostSummary,
  type UsageFilters,
  type UsageSource,
} from "../api";

type Param =
  "range" | "tz" | "agent" | "source" | "provider" | "model" | "group" | "day" | "key" | "mine";

const DEFAULTS: Record<Param, string> = {
  range: "30d",
  tz: "UTC",
  agent: "",
  source: "",
  provider: "",
  model: "",
  group: "model",
  day: "",
  key: "",
  mine: "",
};

const SERIES = SOURCES.map((key) => ({ key, label: SOURCE_LABEL[key] }));

const GROUP_LABEL: Record<CostGroupBy, string> = {
  model: "Model",
  agent: "Agent",
  team: "Team",
  provider: "Provider",
  source: "Source",
};

type Names = Map<string, string> | undefined;
type SetFn = ReturnType<typeof useSearchState<Param>>[1];

/** Label for a breakdown key. An empty key groups records with no agent or no team. */
function groupLabel(group: CostGroupBy, key: string, names: Names): string {
  if (group === "source") return SOURCE_LABEL[key as UsageSource] ?? key;
  if (group === "agent")
    return key ? (names?.get(key) ?? "Unknown agent") : "No agent (imported sessions)";
  if (group === "team") return key || "Unallocated";
  return key;
}

export function UsagePage() {
  const [s, set] = useSearchState(DEFAULTS);
  const filters: UsageFilters = {
    range: s.range,
    agent: s.agent,
    source: s.source,
    provider: s.provider,
    model: s.model,
    group: (s.group as CostGroupBy) || "model",
    mine: s.mine === "1",
  };
  const summary = useCostSummary(filters);
  const providers = useCostFacet(s.range, "provider");
  const models = useCostFacet(s.range, "model");
  const canReadAgents = useCan("registry.agents.read");
  const names = useAgentNames(canReadAgents);
  const canRunImports = useCan("ingestion.imports.run");
  const ingestion = useModuleState("ingestion");
  const local = browserTimeZone();

  return (
    <PageFrame title="Usage & cost">
      <PageHeader
        eyebrow="FinOps"
        title="Usage & cost"
        description="Estimated spend across native runs and Claude Code, Codex and Copilot CLI sessions. Estimates, not invoices."
        actions={canRunImports && ingestion === "available" ? <ImportButton /> : null}
      />
      <div role="search" aria-label="Filter usage" className="flex flex-wrap items-center gap-2">
        <FilterSelect
          label="Date"
          value={s.range}
          allLabel={null}
          defaultValue={DEFAULTS.range}
          onChange={(range) => set({ range, day: "" })}
          options={[
            { value: "7d", label: "Last 7 days" },
            { value: "30d", label: "Last 30 days" },
            { value: "90d", label: "Last 90 days" },
          ]}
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
          options={[...(names.data ?? [])]
            .sort((a, b) => a[1].localeCompare(b[1]))
            .map(([value, label]) => ({ value, label }))}
        />
        <FilterSelect
          label="Source"
          value={s.source}
          icon={<ProviderIcon provider={providerForSource(s.source)} decorative />}
          onChange={(source) => set({ source })}
          options={SERIES.map((x) => ({ value: x.key, label: x.label }))}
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
            onChange={(e) => set({ mine: e.target.checked ? "1" : "", day: "", key: "" })}
          />
          Only my activity
        </label>
      </div>
      <QueryView
        query={summary}
        moduleName="FinOps"
        loading={<LoadingState label="Loading usage" rows={8} />}
      >
        {(data) => <UsageBody data={data} filters={filters} names={names.data} s={s} set={set} />}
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
  names,
  s,
  set,
}: {
  data: CostSummary;
  filters: UsageFilters;
  names: Names;
  s: Record<Param, string>;
  set: SetFn;
}) {
  const observability = useModuleState("observability");
  const canObserve = useCan("observability.read");
  const canBudgets = useCan("finops.budget.read");
  // Run telemetry is not attributed to importers, so it is left out of "Only my activity".
  const overview = useOverview(
    filters,
    observability === "available" && canObserve && !filters.mine,
  );
  const daily = useDailyCost(filters);
  const breakdown = useCostBreakdown(filters, filters.group);
  const t = data.totals;
  const cost = primaryCost(t.costs);
  const pricedShare = t.records
    ? (t.estimated_records + t.provider_reported_records) / t.records
    : 1;
  const o = filters.mine ? undefined : overview.data;
  const telemetry = filters.mine
    ? "Not shown for only my activity"
    : overview.isError
      ? "Run telemetry unavailable"
      : observability !== "available" || !canObserve
        ? "Needs Observability"
        : "Loading run telemetry";
  const silent = o?.sources.filter((x) => x.state === "no_telemetry").length ?? 0;
  const claude = o?.sources.find((x) => x.source === "claude_code");
  const buckets: ChartBucket[] = useMemo(
    () =>
      daily.days.map((d) => ({
        key: d.day,
        label: formatDay(d.day),
        values: Object.fromEntries(SOURCES.map((x) => [x, d.bySource[x] ?? 0])),
        total: d.total,
      })),
    [daily.days],
  );
  const drill: CostDrill = {
    day: s.day || null,
    group: s.key ? filters.group : null,
    key: s.key || null,
  };

  return (
    <>
      <PartialDataBanner freshness={data.freshness} />
      <StatGrid label="Usage totals">
        <Stat
          label="Estimated cost"
          value={cost.amount === null ? "—" : formatMoney(cost.amount, cost.currency)}
          unit={cost.currency}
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
        <Panel aria-labelledby="daily-cost">
          <PanelHeader
            id="daily-cost"
            title="Daily estimated cost by source"
            subtitle={`${daily.currency} · UTC days · select a bar to open its cost lines`}
          />
          <div className="p-4">
            {daily.error ? (
              <RequestError
                error={daily.error}
                moduleName="FinOps"
                compact
                onRetry={daily.refetch}
              />
            ) : daily.isPending ? (
              <LoadingState rows={6} />
            ) : (
              <StackedBarChart
                label="Daily estimated cost by source"
                series={SERIES}
                buckets={buckets}
                format={(v) => formatMoney(v.toFixed(2), daily.currency)}
                selected={s.day || null}
                onSelect={(b) => set({ day: b.key === s.day ? "" : b.key, key: "" })}
              />
            )}
          </div>
        </Panel>
        {canBudgets ? <BudgetsSummary /> : null}
      </div>
      {drill.day || drill.key ? (
        <CostLinesPanel
          filters={filters}
          drill={drill}
          title={
            drill.day
              ? `${formatDay(drill.day)} (UTC)`
              : groupLabel(filters.group, drill.key ?? "", names)
          }
          timeZone={s.tz}
          names={names}
          onClose={() => set({ day: "", key: "" })}
        />
      ) : null}
      <Panel aria-labelledby="breakdown">
        <PanelHeader
          id="breakdown"
          title={`Cost by ${GROUP_LABEL[filters.group].toLowerCase()}`}
          subtitle="Priced with the versioned price table"
          actions={
            <Segmented
              label="Group by"
              value={filters.group}
              onChange={(group) => set({ group, key: "" })}
              items={(Object.keys(GROUP_LABEL) as CostGroupBy[]).map((g) => ({
                value: g,
                label: GROUP_LABEL[g],
              }))}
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
              group={filters.group}
              names={names}
              selected={s.key}
              onSelect={(key) => set({ key: s.key === key ? "" : key, day: "" })}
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

function BreakdownTable({
  items,
  group,
  names,
  selected,
  onSelect,
}: {
  items: CostGroup[];
  group: CostGroupBy;
  names: Names;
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
          const label = groupLabel(group, row.key, names);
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
                {row.key ? (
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
  names: Names;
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
