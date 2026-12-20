import { useQueries } from "@tanstack/react-query";
import { CostValue } from "@/components/domain/Cost";
import { groupPricing, type CostBreakdown, type CostGroup } from "@/features/finops/api";
import { api } from "@/lib/api/client";
import { useTenantKey } from "@/lib/api/queryKeys";
import { useCan, useModuleState } from "@/lib/capabilities/CapabilitiesProvider";
import type { SessionProject, ToolKind } from "../api";

const DAY = 86_400_000;
const WINDOW = 366 * DAY;

export function useProjectCosts(projects: SessionProject[]) {
  const key = useTenantKey();
  const available = useModuleState("finops") === "available";
  const allowed = useCan("finops.cost.read");
  const enabled = available && allowed;
  const dates = new Map<ToolKind, { first: number; until: number }>();
  for (const project of projects) {
    if (!project.first_usage_at || !project.last_usage_at) continue;
    const first = Math.floor(Date.parse(project.first_usage_at) / DAY) * DAY;
    const until = (Math.floor(Date.parse(project.last_usage_at) / DAY) + 1) * DAY;
    for (const { kind } of project.members) {
      const prior = dates.get(kind);
      dates.set(kind, {
        first: Math.min(prior?.first ?? first, first),
        until: Math.max(prior?.until ?? until, until),
      });
    }
  }
  const filters = [...dates].flatMap(([source, { first, until: end }]) => {
    const ranges = [];
    for (let until = end; until > first; until -= WINDOW) {
      ranges.push({
        from: new Date(Math.max(first, until - WINDOW)).toISOString(),
        until: new Date(until).toISOString(),
        source,
        dimension: "session" as const,
      });
    }
    return ranges;
  });
  const queries = useQueries({
    queries: filters.map((query) => ({
      queryKey: key("finops", "breakdown", query),
      queryFn: ({ signal }) => api<CostBreakdown>("/api/v1/finops/breakdown", { query, signal }),
      enabled,
    })),
  });
  const bySource = new Map<ToolKind, Map<string, CostGroup[]>>();
  filters.forEach(({ source }, i) => {
    const bySession = bySource.get(source) ?? new Map<string, CostGroup[]>();
    bySource.set(source, bySession);
    for (const group of queries[i]?.data?.items ?? []) {
      const matching = bySession.get(group.key) ?? [];
      matching.push(group);
      bySession.set(group.key, matching);
    }
  });
  return {
    bySource,
    enabled: enabled && !queries.some((q) => q.isError),
    pending: enabled && queries.some((q) => q.isPending),
  };
}

export function ProjectCost({
  group,
  costs,
}: {
  group: SessionProject;
  costs: ReturnType<typeof useProjectCosts>;
}) {
  return (
    <ProjectMemberCost
      members={group.members}
      hasUsage={group.first_usage_at !== null}
      costs={costs}
    />
  );
}

export function ProjectMemberCost({
  members,
  hasUsage,
  costs,
}: {
  members: SessionProject["members"];
  hasUsage: boolean;
  costs: ReturnType<typeof useProjectCosts>;
}) {
  if (!hasUsage) return <span className="text-muted">—</span>;
  if (!costs.enabled) return <span className="text-muted">Unavailable</span>;
  if (costs.pending) return <span className="text-muted">Loading…</span>;
  const totals = new Map<string, string[]>();
  const pricing = {
    records: 0,
    estimated_records: 0,
    provider_reported_records: 0,
    missing_rate_records: 0,
    missing_token_records: 0,
  };
  for (const { kind, session_ids } of members) {
    const bySession = costs.bySource.get(kind);
    for (const id of session_ids) {
      for (const group of bySession?.get(id) ?? []) {
        pricing.records += group.records;
        pricing.estimated_records += group.estimated_records;
        pricing.provider_reported_records += group.provider_reported_records;
        pricing.missing_rate_records += group.missing_rate_records;
        pricing.missing_token_records += group.missing_token_records ?? 0;
        for (const { currency, total } of group.costs) {
          const amounts = totals.get(currency) ?? [];
          amounts.push(total);
          totals.set(currency, amounts);
        }
      }
    }
  }
  if (pricing.records === 0) return <span className="text-muted">—</span>;
  if (totals.size === 0) return <span className="text-muted">Unpriced</span>;
  return (
    <span className="inline-flex flex-wrap gap-x-2">
      {[...totals]
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([currency, amounts]) => (
          <CostValue
            key={currency}
            cost={sumDecimalStrings(amounts)}
            currency={currency}
            status={groupPricing(pricing)}
          />
        ))}
    </span>
  );
}

function sumDecimalStrings(amounts: string[]): string {
  const scale = amounts.reduce(
    (max, amount) => Math.max(max, amount.split(".")[1]?.length ?? 0),
    0,
  );
  const total = amounts.reduce((acc, amount) => {
    const negative = amount.startsWith("-");
    const [whole = "0", fraction = ""] = (negative ? amount.slice(1) : amount).split(".");
    const units = BigInt(whole + fraction.padEnd(scale, "0"));
    return acc + (negative ? -units : units);
  }, 0n);
  if (scale === 0) return total.toString();
  const digits = (total < 0n ? -total : total).toString().padStart(scale + 1, "0");
  return `${total < 0n ? "-" : ""}${digits.slice(0, -scale)}.${digits.slice(-scale)}`;
}
