import { Download, RefreshCw, X } from "lucide-react";
import { useMemo } from "react";
import { Link } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { CostValue, PricingBadge } from "@/components/domain/Cost";
import { SimulatedTag, StatusPill } from "@/components/ui/Badge";
import { StackedBarChart, type ChartBucket } from "@/components/ui/BarChart";
import { Button, buttonClass, IconButton } from "@/components/ui/Button";
import { FilterSelect } from "@/components/ui/Form";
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
import { FreshnessLine } from "@/components/ui/Freshness";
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
import { useSources, useSyncSource } from "@/features/ingestion/api";
import {
  SOURCE_LABEL,
  useBudgets,
  useUsageFacets,
  useUsageRecords,
  useUsageSummary,
  usageExportUrl,
  type GroupBy,
  type UsageFilters,
  type UsageSource,
  type UsageSummary,
} from "../api";

const DEFAULTS: Record<
  "range" | "tz" | "agent" | "source" | "provider" | "model" | "group" | "day" | "key",
  string
> = {
  range: "30d",
  tz: "UTC",
  agent: "",
  source: "",
  provider: "",
  model: "",
  group: "model",
  day: "",
  key: "",
};

const SERIES: { key: UsageSource; label: string }[] = [
  { key: "runtime", label: SOURCE_LABEL.runtime },
  { key: "claude_code", label: SOURCE_LABEL.claude_code },
  { key: "codex", label: SOURCE_LABEL.codex },
];

const GROUP_LABEL: Record<GroupBy, string> = {
  model: "Model",
  agent: "Agent",
  team: "Team",
  source: "Source",
};

export function UsagePage() {
  const [s, set] = useSearchState(DEFAULTS);
  const filters: UsageFilters = {
    range: s.range,
    tz: s.tz,
    agent: s.agent,
    source: s.source,
    provider: s.provider,
    model: s.model,
    group: (s.group as GroupBy) || "model",
  };
  const summary = useUsageSummary(filters);
  const facets = useUsageFacets();
  const local = browserTimeZone();
  const ingestion = useModuleState("ingestion");
  const canSync = useCan("ingestion.imports.run") && ingestion === "available";

  return (
    <PageFrame title="Usage & cost">
      <PageHeader
        title="Usage & cost"
        description="Estimated spend across native runs, Claude Code and Codex sessions. Estimates, not invoices."
        actions={
          <>
            <a href={usageExportUrl(filters)} className={buttonClass("secondary")} download>
              <Download aria-hidden="true" />
              Export CSV
            </a>
            {canSync ? <SyncButton /> : null}
          </>
        }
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
          onChange={(tz) => set({ tz, day: "" })}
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
          options={(facets.data?.agents ?? []).map((a) => ({ value: a.id, label: a.name }))}
        />
        <FilterSelect
          label="Source"
          value={s.source}
          onChange={(source) => set({ source })}
          options={SERIES.map((x) => ({ value: x.key, label: x.label }))}
        />
        <FilterSelect
          label="Provider"
          value={s.provider}
          onChange={(provider) => set({ provider })}
          options={(facets.data?.providers ?? []).map((p) => ({ value: p, label: p }))}
        />
        <FilterSelect
          label="Model"
          value={s.model}
          onChange={(model) => set({ model })}
          options={(facets.data?.models ?? []).map((m) => ({ value: m, label: m }))}
        />
      </div>
      <QueryView
        query={summary}
        moduleName="FinOps"
        loading={<LoadingState label="Loading usage" rows={8} />}
      >
        {(data) => <UsageBody data={data} filters={filters} s={s} set={set} />}
      </QueryView>
    </PageFrame>
  );
}

function SyncButton() {
  const sources = useSources();
  const sync = useSyncSource();
  const toast = useToast();
  const syncing = sources.data?.items.some((x) => x.status === "syncing") ?? false;
  return (
    <Button
      variant="primary"
      icon={<RefreshCw aria-hidden="true" />}
      loading={sync.isPending || syncing}
      disabled={!sources.data}
      onClick={async () => {
        try {
          for (const source of sources.data?.items ?? []) {
            if (source.status !== "paused") await sync.mutateAsync(source.id);
          }
          toast.success("Sync started. New sessions appear here when it finishes.");
        } catch (e) {
          toast.error(errorMessage(e));
        }
      }}
    >
      {syncing ? "Syncing…" : "Sync sources"}
    </Button>
  );
}

type SetFn = ReturnType<
  typeof useSearchState<
    "range" | "tz" | "agent" | "source" | "provider" | "model" | "group" | "day" | "key"
  >
>[1];

function UsageBody({
  data,
  filters,
  s,
  set,
}: {
  data: UsageSummary;
  filters: UsageFilters;
  s: Record<keyof typeof DEFAULTS, string>;
  set: SetFn;
}) {
  const t = data.totals;
  const successRate = t.completed_runs ? t.succeeded_runs / t.completed_runs : null;
  const buckets: ChartBucket[] = useMemo(
    () =>
      data.daily.map((d) => ({
        key: d.day,
        label: formatDay(d.day),
        values: Object.fromEntries(SERIES.map((x) => [x.key, Number(d.by_source[x.key])])),
        total: Number(d.total),
      })),
    [data.daily],
  );
  const claude = data.sources.find((x) => x.source === "claude_code");
  const selectedLabel = s.key
    ? (data.breakdown.find((b) => b.key === s.key)?.label ?? s.key)
    : null;
  const finopsBudgets = useCan("finops.budget.read");

  return (
    <>
      <PartialDataBanner freshness={data.freshness} />
      <StatGrid label="Usage totals">
        <Stat
          label="Estimated cost"
          value={formatMoney(t.cost, data.currency)}
          unit={data.currency}
          detail={`${formatPercent(t.priced_token_share, 0)} of tokens priced · not an invoice`}
        />
        <Stat
          label="Tokens"
          value={formatCompact(t.tokens)}
          detail={`${formatCompact(t.cache_read_tokens)} cache read · ${formatCompact(t.output_tokens)} output`}
        />
        <Stat
          label="Runs & sessions"
          value={formatCount(t.native_runs + t.imported_sessions)}
          detail={`${formatCount(t.native_runs)} native · ${formatCount(t.imported_sessions)} imported`}
        />
        <Stat
          label="Success rate"
          value={successRate === null ? "—" : formatPercent(successRate)}
          detail={`${formatCount(t.completed_runs)} completed native runs`}
        />
        <Stat
          label="p95 latency"
          value={t.p95_latency_ms === null ? "—" : formatDuration(t.p95_latency_ms)}
          detail={
            t.agents_missing_telemetry
              ? `${t.agents_missing_telemetry} agents missing telemetry`
              : "All agents reporting"
          }
        />
      </StatGrid>
      <FreshnessLine
        freshness={data.freshness}
        timeZone={data.time_zone}
        extra={
          claude?.last_synced_at
            ? `Claude Code synced ${formatRelative(claude.last_synced_at)}`
            : undefined
        }
      />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_340px]">
        <Panel aria-labelledby="daily-cost">
          <PanelHeader
            id="daily-cost"
            title="Daily estimated cost by source"
            subtitle={`${data.currency} · ${timeZoneLabel(data.time_zone)} days · select a bar to open its records`}
          />
          <div className="p-4">
            <StackedBarChart
              label="Daily estimated cost by source"
              series={SERIES}
              buckets={buckets}
              format={(v) => formatMoney(v.toFixed(2), data.currency)}
              selected={s.day || null}
              onSelect={(b) => set({ day: b.key === s.day ? "" : b.key, key: "" })}
            />
          </div>
        </Panel>
        {finopsBudgets ? <BudgetsSummary /> : null}
      </div>
      {s.day || s.key ? (
        <RecordsPanel
          filters={filters}
          day={s.day || null}
          groupKey={s.key || null}
          title={s.day ? formatDay(s.day) : (selectedLabel ?? "")}
          timeZone={data.time_zone}
          onClose={() => set({ day: "", key: "" })}
        />
      ) : null}
      <Panel aria-labelledby="breakdown">
        <PanelHeader
          id="breakdown"
          title={`Cost by ${GROUP_LABEL[filters.group].toLowerCase()}`}
          subtitle="Rates from the versioned rate table"
          actions={
            <Segmented
              label="Group by"
              value={filters.group}
              onChange={(group) => set({ group, key: "" })}
              items={(Object.keys(GROUP_LABEL) as GroupBy[]).map((g) => ({
                value: g,
                label: GROUP_LABEL[g],
              }))}
            />
          }
        />
        {data.breakdown.length === 0 ? (
          <EmptyState title="No usage in this period" compact>
            Change the date range or filters.
          </EmptyState>
        ) : (
          <Table label={`Cost by ${GROUP_LABEL[filters.group]}`}>
            <thead>
              <tr>
                <TH>{GROUP_LABEL[filters.group]}</TH>
                {filters.group === "model" || filters.group === "agent" ? (
                  <TH className="hidden md:table-cell">Provider</TH>
                ) : null}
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
                <TH className="hidden md:table-cell">Rate</TH>
                <TH align="right">Est. cost</TH>
              </tr>
            </thead>
            <tbody>
              {data.breakdown.map((row) => (
                <TR key={row.key} aria-selected={s.key === row.key || undefined}>
                  <TD>
                    <button
                      type="button"
                      className="text-left font-medium text-fg hover:underline"
                      onClick={() => set({ key: s.key === row.key ? "" : row.key, day: "" })}
                      aria-pressed={s.key === row.key}
                    >
                      {filters.group === "model" ? (
                        <span className="code text-[12.5px]">{row.label}</span>
                      ) : (
                        row.label
                      )}
                    </button>
                  </TD>
                  {filters.group === "model" || filters.group === "agent" ? (
                    <TD className="hidden md:table-cell">{row.provider ?? "—"}</TD>
                  ) : null}
                  <TD align="right" className="num hidden sm:table-cell">
                    {formatCount(row.uncached_input)}
                  </TD>
                  <TD align="right" className="num hidden lg:table-cell">
                    {formatCount(row.cache_read)}
                  </TD>
                  <TD align="right" className="num hidden lg:table-cell">
                    {formatCount(row.cache_write)}
                  </TD>
                  <TD align="right" className="num hidden sm:table-cell">
                    {formatCount(row.output)}
                  </TD>
                  <TD className="hidden md:table-cell">
                    <PricingBadge status={row.pricing_status} rateVersion={row.rate_version} />
                  </TD>
                  <TD align="right">
                    <CostValue
                      cost={row.cost}
                      currency={data.currency}
                      status={row.pricing_status}
                      unmeteredLabel="Unpriced"
                    />
                  </TD>
                </TR>
              ))}
            </tbody>
          </Table>
        )}
        <PanelFooter>
          Token counts are exact; costs are estimates in {data.currency}. <SimulatedTag /> rows used
          the deterministic local provider. Unpriced models have no rate yet.
        </PanelFooter>
      </Panel>
    </>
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
          {budgets.data.items.map((b) => {
            const ratio = Number(b.spent) / Number(b.limit);
            return (
              <li key={b.id}>
                <div className="mb-1.5 flex items-baseline gap-2 text-sm">
                  <span className="font-medium">{b.name}</span>
                  <span className="num ml-auto text-fg-2">
                    {formatMoney(b.spent, b.currency)} / {formatMoney(b.limit, b.currency)}
                  </span>
                </div>
                <ProgressBar
                  value={Number(b.spent)}
                  max={Number(b.limit)}
                  label={`${b.name} budget used`}
                  hot={ratio >= Number(b.warn_at)}
                />
              </li>
            );
          })}
          <li className="text-xs text-muted">
            <StatusPill tone="neutral">Advisory</StatusPill> Budgets warn; they don't stop runs.
          </li>
        </ul>
      )}
    </Panel>
  );
}

function RecordsPanel({
  filters,
  day,
  groupKey,
  title,
  timeZone,
  onClose,
}: {
  filters: UsageFilters;
  day: string | null;
  groupKey: string | null;
  title: string;
  timeZone: string;
  onClose: () => void;
}) {
  const { cursor, hasPrevious, next, previous } = useCursor();
  const records = useUsageRecords({ ...filters, day, key: groupKey }, cursor);
  return (
    <Panel aria-labelledby="usage-records">
      <PanelHeader
        id="usage-records"
        title={`Usage records · ${title}`}
        subtitle={`Times in ${timeZoneLabel(timeZone)}`}
        actions={
          <IconButton label="Close usage records" onClick={onClose}>
            <X aria-hidden="true" />
          </IconButton>
        }
      />
      <QueryView
        query={records}
        moduleName="FinOps"
        compact
        loading={<LoadingState rows={4} />}
        isEmpty={(d) => d.items.length === 0}
        empty={<EmptyState title="No records" compact />}
      >
        {(data) => (
          <>
            <Table label="Usage records">
              <thead>
                <tr>
                  <TH>Time</TH>
                  <TH>Source</TH>
                  <TH className="hidden md:table-cell">Agent</TH>
                  <TH className="hidden md:table-cell">Model</TH>
                  <TH align="right">Events</TH>
                  <TH align="right" className="hidden lg:table-cell">
                    Tokens
                  </TH>
                  <TH align="right">Est. cost</TH>
                </tr>
              </thead>
              <tbody>
                {data.items.map((r) => (
                  <TR key={r.id}>
                    <TD className="whitespace-nowrap">{formatDateTime(r.occurred_at, timeZone)}</TD>
                    <TD>{SOURCE_LABEL[r.source]}</TD>
                    <TD className="hidden md:table-cell">
                      {r.agent ? (
                        <Link to={`/registry/${r.agent.id}`} className="hover:underline">
                          {r.agent.name}
                        </Link>
                      ) : (
                        <span className="text-muted">—</span>
                      )}
                    </TD>
                    <TD className="code hidden text-xs md:table-cell">{r.model}</TD>
                    <TD align="right" className="num">
                      {formatCount(r.events)}
                    </TD>
                    <TD align="right" className="num hidden lg:table-cell">
                      {formatCount(r.uncached_input + r.cache_read + r.cache_write + r.output)}
                    </TD>
                    <TD align="right">
                      <CostValue
                        cost={r.cost}
                        status={r.pricing_status}
                        precise
                        unmeteredLabel="Unpriced"
                      />
                    </TD>
                  </TR>
                ))}
              </tbody>
            </Table>
            <Pagination
              summary={data.total !== undefined ? `${formatCount(data.total)} records` : "Records"}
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
