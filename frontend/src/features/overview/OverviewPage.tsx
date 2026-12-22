import { ArrowUpRight, CalendarDays } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link, Navigate } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { Avatar } from "@/components/ui/Avatar";
import { ButtonLink } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";
import { Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { RankedBars } from "@/components/ui/RankedBars";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { Stat } from "@/components/ui/Stat";
import { TimeSeriesChart } from "@/components/ui/TimeSeriesChart";
import {
  daysIn,
  primaryCost,
  SOURCE_LABEL,
  tokenSum,
  type CostGroup,
  type UsageSource,
} from "@/features/finops/api";
import { KIND_LABEL, LIFECYCLE_LABEL } from "@/features/registry/api";
import { useSession } from "@/lib/auth/session";
import {
  useCan,
  useCapabilitiesQuery,
  useModuleState,
} from "@/lib/capabilities/CapabilitiesProvider";
import { formatCompact, formatCount, formatDate, formatMoney } from "@/lib/format";
import { useOverviewCatalog, useOverviewShares, useOverviewSpend } from "./api";
import { ChartLayout } from "./ChartLayout";

function usageCost(item: CostGroup) {
  const cost = primaryCost(item.costs);
  return cost.amount === null
    ? "No priced spend"
    : `${formatMoney(cost.amount, cost.currency)} ${cost.currency}${cost.others ? ` · +${cost.others} currencies` : ""}`;
}

const RANGES = [
  ["7d", "Last 7 days"],
  ["30d", "Last 30 days"],
  ["90d", "Last 90 days"],
] as const;
const DAY_LABEL = new Intl.DateTimeFormat(undefined, {
  month: "short",
  day: "numeric",
  timeZone: "UTC",
});
const SPEND_SERIES = [{ key: "spend", label: "Priced spend", color: "var(--accent)" }];
const LINK =
  "inline-flex items-center gap-1 text-xs font-semibold text-accent-text hover:underline";

function More({ to, children }: { to: string; children: ReactNode }) {
  return (
    <Link to={to} className={LINK}>
      {children}
      <ArrowUpRight aria-hidden="true" className="size-3.5" />
    </Link>
  );
}

function ChartBody({ children }: { children: ReactNode }) {
  return (
    <div className="min-h-0 flex-1 overflow-auto [&>div:has(>svg)]:min-h-full">{children}</div>
  );
}

function ModuleEmpty({
  title,
  module,
  children,
}: {
  title: string;
  module: string;
  children?: ReactNode;
}) {
  const state = useModuleState(module);
  return (
    <EmptyState
      title={title}
      compact
      action={
        state === "unlicensed" ? (
          <ButtonLink to="/admin/modules">View modules & licenses</ButtonLink>
        ) : undefined
      }
    >
      {state === "unlicensed" ? children : "This module is not available for your current access."}
    </EmptyState>
  );
}

function amounts(group: CostGroup | undefined, currency: string) {
  return group?.costs.find((cost) => cost.currency === currency)?.total;
}

function compare(current: number | string, previous: number | string | undefined) {
  const baseline = previous === undefined ? 0 : Number(previous);
  return baseline > 0 ? { percent: (Number(current) / baseline - 1) * 100 } : undefined;
}

export function OverviewPage() {
  const { tenantId, me } = useSession();
  if (!tenantId || !me) return <Navigate to="/" replace />;
  const storageKey = `agentos:overview:charts:${tenantId}:${me.user.id}`;
  return <TenantOverview key={storageKey} storageKey={storageKey} />;
}

function TenantOverview({ storageKey }: { storageKey: string }) {
  const { me } = useSession();
  const capabilities = useCapabilitiesQuery();
  const [range, setRange] = useState<string>("30d");
  const finops = useCan("finops.cost.read");
  const registry = useCan("registry.agents.read");
  const marketplace = useCan("marketplace.listings.read");
  const spend = useOverviewSpend(range, finops);
  const catalog = useOverviewCatalog(registry);
  const shares = useOverviewShares(marketplace);
  const total = spend.current.data?.totals;
  const previous = spend.prior.data?.totals;
  const { currency, amount, others } = primaryCost(total?.costs ?? []);
  const money = (value: number) => formatMoney(String(value), currency);
  const axisMoney = (value: number) =>
    new Intl.NumberFormat(undefined, {
      style: "currency",
      currency,
      notation: "compact",
      maximumFractionDigits: 1,
    }).format(value);
  const dailyByDate = new Map(spend.daily.data?.items.map((item) => [item.key, item]));
  const days = daysIn(spend.window);
  const trend = days.map((day) => ({
    label: DAY_LABEL.format(new Date(day)),
    values: { spend: Number(amounts(dailyByDate.get(day), currency) ?? 0) },
  }));
  const agentNames = new Map(catalog.data?.map((a) => [a.id, a.name]));
  const unpriced = (total?.missing_rate_records ?? 0) + (total?.missing_token_records ?? 0);
  const rankings = [
    {
      id: "teams",
      title: "Top teams",
      query: spend.teams,
      label: (key: string) => (key && key !== "unassigned" ? key : "Unallocated"),
    },
    {
      id: "agentSpend",
      title: "Top agents by spend",
      query: spend.agents,
      label: (key: string) => agentNames.get(key) ?? "Unattributed or not visible",
    },
    { id: "models", title: "Top models", query: spend.models, label: (key: string) => key },
  ] as const;

  return (
    <PageFrame title="Overview">
      <PageHeader
        eyebrow={me?.tenant?.name ?? "Organization workspace"}
        title="Overview"
        description="Track AI spend and agent usage, and discover what your organization is building."
        actions={
          finops ? (
            <label className="inline-flex min-h-9 items-center gap-2 rounded-md border border-line bg-surface px-3 text-sm font-medium shadow-card">
              <CalendarDays aria-hidden="true" className="size-4 text-muted" />
              <span className="sr-only">Spend period</span>
              <select
                value={range}
                onChange={(event) => setRange(event.target.value)}
                className="bg-surface py-2 pr-1 text-fg"
              >
                {RANGES.map(([value, label]) => (
                  <option key={value} value={value}>
                    {label}
                  </option>
                ))}
              </select>
            </label>
          ) : undefined
        }
      />
      {capabilities.isPending ? (
        <Panel>
          <LoadingState label="Loading workspace" />
        </Panel>
      ) : (
        <>
          <section aria-labelledby="overview-spend" className="grid gap-3">
            <div className="flex items-center justify-between gap-3">
              <h2 id="overview-spend" className="text-lg font-semibold">
                AI spend
              </h2>
              {finops && <More to="/usage">Explore usage</More>}
            </div>
            {!finops ? (
              <Panel>
                <ModuleEmpty title="Spend insights unavailable" module="finops">
                  Enable FinOps to track AI spend and usage.
                </ModuleEmpty>
              </Panel>
            ) : (
              <>
                <QueryView
                  query={spend.current}
                  moduleName="FinOps"
                  loading={
                    <Panel>
                      <LoadingState label="Loading spend totals" rows={2} />
                    </Panel>
                  }
                >
                  {() => (
                    <div className="grid gap-3 sm:grid-cols-3">
                      <Stat
                        label="Priced spend"
                        value={formatMoney(amount, currency)}
                        delta={
                          amount === null ? undefined : compare(amount, amounts(previous, currency))
                        }
                        sparkline={
                          spend.daily.data ? trend.map((point) => point.values.spend) : undefined
                        }
                        detail={
                          others
                            ? `Showing ${currency} only · ${others} other ${others === 1 ? "currency" : "currencies"}`
                            : "Reported and estimated costs"
                        }
                      />
                      <Stat
                        label="Tokens used"
                        value={formatCompact(total ? tokenSum(total.tokens) : undefined)}
                        delta={compare(
                          total ? tokenSum(total.tokens) : 0,
                          previous ? tokenSum(previous.tokens) : undefined,
                        )}
                        detail="Input, cache, and output"
                      />
                      <Stat
                        label="Usage records"
                        value={formatCount(total?.records)}
                        delta={compare(total?.records ?? 0, previous?.records)}
                        detail={`${formatCount(unpriced)} unpriced`}
                      />
                    </div>
                  )}
                </QueryView>
                <ChartLayout
                  storageKey={storageKey}
                  charts={{
                    daily: (
                      <Panel>
                        <PanelHeader title="Daily spend" subtitle={`${currency} · UTC`} />
                        <ChartBody>
                          <QueryView
                            query={spend.daily}
                            moduleName="FinOps"
                            isEmpty={(data) =>
                              !data.items.some((item) => amounts(item, currency) !== undefined)
                            }
                            empty={<EmptyState title="No priced spend in this period" compact />}
                          >
                            {() => (
                              <div className="h-full p-4">
                                <TimeSeriesChart
                                  label="Daily spend trend"
                                  points={trend}
                                  series={SPEND_SERIES}
                                  formatValue={money}
                                  formatAxis={axisMoney}
                                  fillHeight
                                />
                              </div>
                            )}
                          </QueryView>
                        </ChartBody>
                      </Panel>
                    ),
                    agents: (
                      <Panel>
                        <PanelHeader
                          title="Most used agents"
                          subtitle="Visible agents ranked by metered tokens"
                          as="h3"
                        />
                        <ChartBody>
                          {!registry ? (
                            <ModuleEmpty title="Agent activity unavailable" module="registry" />
                          ) : (
                            <QueryView query={catalog} moduleName="Registry">
                              {() => (
                                <QueryView query={spend.agents} moduleName="FinOps">
                                  {(data) => {
                                    const items = data.items
                                      .filter((item) => agentNames.has(item.key))
                                      .map((item) => {
                                        return {
                                          key: item.key,
                                          label: (
                                            <Link
                                              to={`/registry/${item.key}`}
                                              className="hover:underline"
                                            >
                                              {agentNames.get(item.key)}
                                            </Link>
                                          ),
                                          value: tokenSum(item.tokens),
                                          detail: usageCost(item),
                                        };
                                      })
                                      .filter((item) => item.value > 0)
                                      .sort(
                                        (a, b) => b.value - a.value || a.key.localeCompare(b.key),
                                      )
                                      .slice(0, 5);
                                    return items.length ? (
                                      <div className="p-4">
                                        <RankedBars
                                          label="Most used agents"
                                          items={items}
                                          formatValue={(value) => `${formatCompact(value)} tokens`}
                                        />
                                      </div>
                                    ) : (
                                      <EmptyState
                                        title="No token usage attributed to visible agents"
                                        compact
                                      />
                                    );
                                  }}
                                </QueryView>
                              )}
                            </QueryView>
                          )}
                        </ChartBody>
                      </Panel>
                    ),
                    assistants: (
                      <Panel>
                        <PanelHeader
                          title="AI assistants"
                          subtitle="Coding tools ranked by metered tokens"
                          as="h3"
                          actions={
                            <Link
                              className="text-sm text-accent hover:underline"
                              to="/usage?assistants=1&group=source"
                            >
                              View usage
                            </Link>
                          }
                        />
                        <ChartBody>
                          <QueryView
                            query={spend.assistants}
                            moduleName="FinOps"
                            isEmpty={(data) => !data.items.length}
                            empty={<EmptyState title="No assistant usage in this period" compact />}
                          >
                            {(data) => (
                              <div className="p-4">
                                <RankedBars
                                  label="AI assistants"
                                  items={data.items
                                    .map((item) => ({
                                      key: item.key,
                                      label: SOURCE_LABEL[item.key as UsageSource] ?? item.key,
                                      value: tokenSum(item.tokens),
                                      detail: usageCost(item),
                                    }))
                                    .sort(
                                      (a, b) => b.value - a.value || a.key.localeCompare(b.key),
                                    )}
                                  formatValue={(value) => `${formatCompact(value)} tokens`}
                                />
                              </div>
                            )}
                          </QueryView>
                        </ChartBody>
                      </Panel>
                    ),
                    ...(Object.fromEntries(
                      rankings.map(({ id, title, query, label }) => [
                        id,
                        <Panel>
                          <PanelHeader title={title} as="h3" />
                          <ChartBody>
                            <QueryView query={query} moduleName="FinOps">
                              {(data) => {
                                const items = data.items
                                  .filter(
                                    (item) =>
                                      title !== "Top agents by spend" || agentNames.has(item.key),
                                  )
                                  .flatMap((item) => {
                                    const cost = amounts(item, currency);
                                    return cost === undefined
                                      ? []
                                      : [
                                          {
                                            key: item.key,
                                            label: label(item.key),
                                            value: Number(cost),
                                          },
                                        ];
                                  })
                                  .sort((a, b) => b.value - a.value)
                                  .slice(0, 5);
                                return items.length ? (
                                  <div className="p-4">
                                    <RankedBars label={title} items={items} formatValue={money} />
                                  </div>
                                ) : (
                                  <EmptyState title="No priced spend" compact />
                                );
                              }}
                            </QueryView>
                          </ChartBody>
                        </Panel>,
                      ]),
                    ) as Record<(typeof rankings)[number]["id"], ReactNode>),
                  }}
                />
              </>
            )}
          </section>
          <div className="grid items-start gap-4 md:grid-cols-2">
            <Panel>
              <PanelHeader
                title="Catalog health"
                actions={registry && <More to="/registry">Open registry</More>}
              />
              {registry ? (
                <QueryView
                  query={catalog}
                  moduleName="Registry"
                  isEmpty={(items) => !items.length}
                  empty={<EmptyState title="No agents registered yet" compact />}
                >
                  {(items) => (
                    <div className="space-y-4 p-4">
                      <div className="flex items-baseline gap-2">
                        <strong className="text-2xl font-semibold tabular-nums">
                          {formatCount(items.length)}
                        </strong>
                        <span className="text-sm text-muted">visible agents</span>
                      </div>
                      <div className="grid gap-3 sm:grid-cols-2">
                        <Counts
                          label="By kind"
                          items={Object.entries(KIND_LABEL)
                            .filter(([kind]) => kind !== "assistant")
                            .map(([kind, label]) => [
                              label,
                              items.filter((agent) => agent.kind === kind).length,
                            ])}
                        />
                        <Counts
                          label="By lifecycle"
                          items={Object.entries(LIFECYCLE_LABEL).map(([lifecycle, label]) => [
                            label,
                            items.filter((agent) => agent.lifecycle === lifecycle).length,
                          ])}
                        />
                      </div>
                      <h3 className="border-t border-line pt-3 text-sm font-semibold">
                        Recently added
                      </h3>
                      <ul className="grid gap-3">
                        {items.slice(0, 4).map((agent) => (
                          <ActivityRow
                            key={agent.id}
                            name={agent.name}
                            detail={KIND_LABEL[agent.kind]}
                            date={agent.created_at}
                            to={`/registry/${agent.id}`}
                          />
                        ))}
                      </ul>
                    </div>
                  )}
                </QueryView>
              ) : (
                <ModuleEmpty title="Catalog unavailable" module="registry" />
              )}
            </Panel>
            <Panel>
              <PanelHeader
                title="Recent marketplace shares"
                actions={marketplace && <More to="/marketplace">Open marketplace</More>}
              />
              {marketplace ? (
                <QueryView
                  query={shares}
                  moduleName="Marketplace"
                  isEmpty={(items) => !items.length}
                  empty={<EmptyState title="No agents shared yet" compact />}
                >
                  {(items) => (
                    <ul className="grid gap-3 p-4">
                      {items.map((listing) => (
                        <ActivityRow
                          key={listing.id}
                          name={listing.agent.name}
                          detail={KIND_LABEL[listing.agent.kind]}
                          date={listing.published_at}
                          to={`/marketplace?q=${encodeURIComponent(listing.agent.name)}`}
                        />
                      ))}
                    </ul>
                  )}
                </QueryView>
              ) : (
                <ModuleEmpty title="Marketplace shares unavailable" module="marketplace">
                  Enable Marketplace to see agents shared with your organization.
                </ModuleEmpty>
              )}
            </Panel>
          </div>
        </>
      )}
    </PageFrame>
  );
}

function Counts({ label, items }: { label: string; items: [string, number][] }) {
  return (
    <div className="rounded-md bg-surface-2 p-3">
      <h3 className="mb-2 text-xs font-semibold tracking-wide text-muted uppercase">{label}</h3>
      <dl className="grid gap-1">
        {items.map(([name, value]) => (
          <div key={name} className="flex justify-between gap-2 text-sm">
            <dt>{name}</dt>
            <dd className="tabular-nums">{formatCount(value)}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

function ActivityRow({
  name,
  date,
  detail,
  to,
}: {
  name: string;
  date: string | null;
  detail: string;
  to: string;
}) {
  return (
    <li className="flex items-center gap-2.5">
      <Avatar name={name} tone="accent" className="size-8 rounded-md" />
      <div className="min-w-0 flex-1">
        <Link
          to={to}
          className="block truncate text-sm font-semibold hover:text-accent-text hover:underline"
        >
          {name}
        </Link>
        <div className="text-xs text-muted">{detail}</div>
      </div>
      {date && (
        <time dateTime={date} className="shrink-0 text-xs text-muted">
          {formatDate(date)}
        </time>
      )}
    </li>
  );
}
