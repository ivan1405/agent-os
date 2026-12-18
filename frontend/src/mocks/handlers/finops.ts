import { http, HttpResponse } from "msw";
import type { GroupBy, UsageBreakdownRow, UsageSource, UsageSummary } from "@/features/finops/api";
import type { PricingStatus } from "@/lib/api/types";
import type { MockUsageRecord, TenantData } from "../data/seed";
import { db } from "../db";
import { errorResponse, freshness, guard, paginate, API } from "../http";

const DAY = 86_400_000;
const SOURCES: UsageSource[] = ["runtime", "claude_code", "codex"];

function dayKey(isoTime: string, tz: string): string {
  return new Intl.DateTimeFormat("en-CA", {
    timeZone: tz,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  }).format(new Date(isoTime));
}

function validTz(tz: string | null): string {
  if (!tz) return "UTC";
  try {
    new Intl.DateTimeFormat("en-US", { timeZone: tz });
    return tz;
  } catch {
    return "UTC";
  }
}

function groupKey(
  record: MockUsageRecord,
  group: GroupBy,
): { key: string; label: string; provider: string | null } {
  switch (group) {
    case "agent":
      return record.agent
        ? { key: record.agent.id, label: record.agent.name, provider: record.provider }
        : {
            key: `src:${record.source}`,
            label: record.source === "codex" ? "Codex sessions" : "Claude Code sessions",
            provider: record.provider,
          };
    case "team":
      return {
        key: record.team ?? "unassigned",
        label: record.team ?? "Unassigned",
        provider: null,
      };
    case "source":
      return {
        key: record.source,
        label: { runtime: "Native runtime", claude_code: "Claude Code", codex: "Codex" }[
          record.source
        ],
        provider: null,
      };
    default:
      return { key: record.model, label: record.model, provider: record.provider };
  }
}

function filtered(data: TenantData, url: URL) {
  const p = url.searchParams;
  const tz = validTz(p.get("tz"));
  const range = p.get("range") ?? "30d";
  const days = range === "7d" ? 7 : range === "90d" ? 90 : 30;
  const today = dayKey(new Date().toISOString(), tz);
  const dayList: string[] = [];
  for (let i = days - 1; i >= 0; i--)
    dayList.push(dayKey(new Date(Date.now() - i * DAY).toISOString(), tz));
  const first = dayList[0]!;
  const records = data.usage.filter((u) => {
    const d = dayKey(u.occurred_at, tz);
    return (
      d >= first &&
      d <= today &&
      (!p.get("agent_id") || u.agent?.id === p.get("agent_id")) &&
      (!p.get("source") || u.source === p.get("source")) &&
      (!p.get("provider") || u.provider === p.get("provider")) &&
      (!p.get("model") || u.model === p.get("model")) &&
      !(db.unavailable.has("runtime") && u.source === "runtime") &&
      !(db.unavailable.has("ingestion") && u.source !== "runtime")
    );
  });
  return { tz, dayList, records, group: (p.get("group_by") as GroupBy) || "model" };
}

const tokens = (u: MockUsageRecord) => u.uncached_input + u.cache_read + u.cache_write + u.output;

export const finopsHandlers = [
  http.get(`${API}/usage/facets`, async () => {
    const ctx = await guard("finops.cost.read");
    if (ctx instanceof Response) return ctx;
    const agents = new Map<string, string>();
    for (const u of ctx.data.usage) if (u.agent) agents.set(u.agent.id, u.agent.name);
    return HttpResponse.json({
      agents: [...agents]
        .map(([id, name]) => ({ id, name }))
        .sort((a, b) => a.name.localeCompare(b.name)),
      providers: [...new Set(ctx.data.usage.map((u) => u.provider))].sort(),
      models: [...new Set(ctx.data.usage.map((u) => u.model))].sort(),
    });
  }),
  http.get(`${API}/usage/summary`, async ({ request }) => {
    const ctx = await guard("finops.cost.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const { tz, dayList, records, group } = filtered(ctx.data, url);
    const daily = dayList.map((day) => {
      const by = Object.fromEntries(SOURCES.map((s) => [s, 0])) as Record<UsageSource, number>;
      for (const u of records)
        if (dayKey(u.occurred_at, tz) === day) by[u.source] += Number(u.cost ?? 0);
      const total = SOURCES.reduce((s, k) => s + by[k], 0);
      return {
        day,
        by_source: Object.fromEntries(SOURCES.map((s) => [s, by[s].toFixed(2)])) as Record<
          UsageSource,
          string
        >,
        total: total.toFixed(2),
      };
    });
    const groups = new Map<
      string,
      UsageBreakdownRow & { statuses: Set<PricingStatus>; costSum: number; hasNull: boolean }
    >();
    for (const u of records) {
      const g = groupKey(u, group);
      const row = groups.get(g.key) ?? {
        ...g,
        uncached_input: 0,
        cache_read: 0,
        cache_write: 0,
        output: 0,
        rate_version: u.rate_version,
        cost: null,
        pricing_status: u.pricing_status,
        statuses: new Set(),
        costSum: 0,
        hasNull: false,
      };
      row.uncached_input += u.uncached_input;
      row.cache_read += u.cache_read;
      row.cache_write += u.cache_write;
      row.output += u.output;
      row.statuses.add(u.pricing_status);
      if (u.cost === null) row.hasNull = true;
      else row.costSum += Number(u.cost);
      if (group !== "model") row.rate_version = null;
      groups.set(g.key, row);
    }
    const breakdown: UsageBreakdownRow[] = [...groups.values()]
      .map(({ statuses, costSum, hasNull, ...row }) => ({
        ...row,
        cost: hasNull && costSum === 0 ? null : costSum.toFixed(2),
        pricing_status: statuses.size > 1 ? "mixed" : statuses.values().next().value!,
      }))
      .sort((a, b) => Number(b.cost ?? -1) - Number(a.cost ?? -1));
    const allTokens = records.reduce((s, u) => s + tokens(u), 0);
    const pricedTokens = records
      .filter((u) => u.pricing_status === "priced")
      .reduce((s, u) => s + tokens(u), 0);
    const runtime = records.filter((u) => u.source === "runtime");
    const latencies = runtime.map((u) => u.latency_ms).sort((a, b) => a - b);
    const missing = [
      ...(db.unavailable.has("runtime") ? ["Native runtime"] : []),
      ...(db.unavailable.has("ingestion") ? ["Claude Code", "Codex"] : []),
    ];
    const summary: UsageSummary = {
      freshness: freshness(missing.length > 0, missing.length ? missing : undefined),
      currency: "USD",
      time_zone: tz,
      from: dayList[0]!,
      to: dayList[dayList.length - 1]!,
      sources: ctx.data.sources.map((s) => ({ source: s.kind, last_synced_at: s.last_sync_at })),
      totals: {
        cost: records.reduce((s, u) => s + Number(u.cost ?? 0), 0).toFixed(2),
        priced_token_share: allTokens ? (pricedTokens / allTokens).toFixed(4) : "0",
        tokens: allTokens,
        cache_read_tokens: records.reduce((s, u) => s + u.cache_read, 0),
        output_tokens: records.reduce((s, u) => s + u.output, 0),
        native_runs: runtime.reduce((s, u) => s + u.events, 0),
        imported_sessions: records
          .filter((u) => u.source !== "runtime")
          .reduce((s, u) => s + u.events, 0),
        completed_runs: runtime.reduce((s, u) => s + u.events, 0),
        succeeded_runs: runtime.reduce((s, u) => s + u.succeeded, 0),
        p95_latency_ms: latencies.length ? latencies[Math.floor(latencies.length * 0.95)]! : null,
        agents_missing_telemetry: ctx.data.agents.filter(
          (a) => a.source === "external" && a.status === "approved",
        ).length,
      },
      daily,
      breakdown,
    };
    return HttpResponse.json(summary);
  }),
  http.get(`${API}/usage/records.csv`, async ({ request }) => {
    const ctx = await guard("finops.cost.read");
    if (ctx instanceof Response) return ctx;
    const { records } = filtered(ctx.data, new URL(request.url));
    const header =
      "occurred_at,source,agent,provider,model,events,uncached_input,cache_read,cache_write,output,cost_usd,pricing_status,rate_version";
    const lines = records.map((u) =>
      [
        u.occurred_at,
        u.source,
        u.agent?.name ?? "",
        u.provider,
        u.model,
        u.events,
        u.uncached_input,
        u.cache_read,
        u.cache_write,
        u.output,
        u.cost ?? "",
        u.pricing_status,
        u.rate_version ?? "",
      ].join(","),
    );
    return new HttpResponse([header, ...lines].join("\n"), {
      headers: {
        "Content-Type": "text/csv",
        "Content-Disposition": 'attachment; filename="usage-sample.csv"',
      },
    });
  }),
  http.get(`${API}/usage/records`, async ({ request }) => {
    const ctx = await guard("finops.cost.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const { tz, records, group } = filtered(ctx.data, url);
    const day = url.searchParams.get("day");
    const key = url.searchParams.get("group_key");
    const items = records
      .filter(
        (u) =>
          (!day || dayKey(u.occurred_at, tz) === day) && (!key || groupKey(u, group).key === key),
      )
      .map(({ succeeded: _s, latency_ms: _l, ...rest }) => rest);
    return HttpResponse.json({ ...paginate(items, url, 10), total: items.length });
  }),
  http.get(`${API}/budgets`, async () => {
    const ctx = await guard("finops.budget.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json({ items: ctx.data.budgets, freshness: freshness() });
  }),
  http.put(`${API}/budgets/:id`, async ({ params, request }) => {
    const ctx = await guard("finops.budget.write");
    if (ctx instanceof Response) return ctx;
    const budget = ctx.data.budgets.find((b) => b.id === params.id);
    if (!budget) return errorResponse(404, "not_found", "Budget not found.");
    const body = (await request.json()) as {
      limit: string;
      warn_at: string;
      enforcement: "advisory" | "block";
    };
    const issues = [];
    if (!/^\d+(\.\d{1,2})?$/.test(body.limit) || Number(body.limit) <= 0)
      issues.push({
        field: "limit",
        issue: "Enter an amount greater than 0 with at most 2 decimals.",
      });
    if (!(Number(body.warn_at) > 0 && Number(body.warn_at) <= 1))
      issues.push({ field: "warn_at", issue: "Enter a percentage between 1 and 100." });
    if (issues.length)
      return errorResponse(422, "validation_failed", "Some fields need attention.", issues);
    Object.assign(budget, {
      limit: Number(body.limit).toFixed(2),
      warn_at: body.warn_at,
      enforcement: body.enforcement,
    });
    return HttpResponse.json(budget);
  }),
  http.get(`${API}/rates`, async () => {
    const ctx = await guard("finops.cost.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json({ items: ctx.data.rates, next_cursor: null });
  }),
];
