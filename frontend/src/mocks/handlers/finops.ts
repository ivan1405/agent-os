/**
 * AGENTOS_MOCK_LAYER — FinOps (contracts/http/finops/v1/openapi.yaml) and the observability
 * overview (contracts/http/observability/v1/openapi.yaml). Both derive from the same usage records.
 */
import { http, HttpResponse } from "msw";
import type {
  Allocation,
  BreakdownItem,
  Budget,
  BudgetInput,
  BudgetPatch,
  CostBasis,
  CostGroup,
  CostLine,
  Overview,
  PriceVersion,
  PriceVersionInput,
  Repricing,
  RepricingInput,
  SeriesGroup,
  UsageSource,
} from "@/features/finops/api";
import type { MockBudget, MockUsageRecord, TenantData } from "../data/seed";
import { errorResponse, guard, paginate, API } from "../http";

const DAY = 86_400_000;
const DECIMAL = /^[0-9]{1,12}(\.[0-9]{1,12})?$/;
const DIMENSIONS = [
  "team",
  "person",
  "agent",
  "model",
  "provider",
  "source",
  "session",
  "date",
] as const;
const SPLITS = ["team", "person", "agent", "model", "provider", "source"] as const;
const GRANULARITIES = ["day", "week", "month"] as const;
const SCOPES = ["tenant", "team", "agent", "model", "source"] as const;
const SOURCES: UsageSource[] = ["native", "claude_code", "codex"];
const NOTICE = "Estimated from token usage and versioned price tables. Not an invoice.";
type Detail = { field: string; issue: string };

function asOf(): string {
  const t = new Date(Date.now() - 3 * 60_000);
  t.setUTCSeconds(0, 0);
  return t.toISOString();
}

function finopsFreshness() {
  return {
    as_of: asOf(),
    consumer_last_seen_at: new Date(Date.now() - 60_000).toISOString(),
    last_received_at: asOf(),
    missing_sources: [],
    partial: false,
    skipped_days_pending: 0,
  };
}

function teamOf(data: TenantData, u: MockUsageRecord): string {
  const allocation = u.agent && data.allocations.find((a) => a.agent_id === u.agent!.id);
  return allocation ? allocation.team : (u.team ?? "unassigned");
}

function personOf(u: MockUsageRecord): string {
  return u.imported_by ?? u.initiated_by ?? "unattributed";
}

/** Per-person spend needs finops.people.read, like the service. */
async function peopleGuard(url: URL): Promise<Response | null> {
  const p = url.searchParams;
  if (!p.get("person") && p.get("dimension") !== "person" && p.get("split") !== "person")
    return null;
  const ctx = await guard("finops.people.read");
  return ctx instanceof Response ? ctx : null;
}

/** UTC start of the day, ISO week (Monday) or month, as YYYY-MM-DD. */
function periodOf(t: number, granularity: (typeof GRANULARITIES)[number]): string {
  const d = new Date(t);
  d.setUTCHours(0, 0, 0, 0);
  if (granularity === "week") d.setUTCDate(d.getUTCDate() - ((d.getUTCDay() + 6) % 7));
  if (granularity === "month") d.setUTCDate(1);
  return d.toISOString().slice(0, 10);
}

function periodsIn(
  window: { from: string; until: string },
  granularity: (typeof GRANULARITIES)[number],
): string[] {
  const out: string[] = [];
  const last = periodOf(Date.parse(window.until) - 1, granularity);
  for (let t = Date.parse(window.from); ; t += DAY) {
    const period = periodOf(t, granularity);
    if (out.at(-1) !== period) out.push(period);
    if (period === last) return out;
  }
}

function basisOf(u: MockUsageRecord): CostBasis {
  return u.pricing_status === "unpriced" ? "unpriced" : "estimated";
}

/** Records in [from, until) matching the shared filters, or a 422 for a bad window. */
function select(data: TenantData, url: URL, userId: string) {
  const p = url.searchParams;
  const untilDefault = new Date();
  untilDefault.setUTCHours(0, 0, 0, 0);
  const until = p.get("until") ? Date.parse(p.get("until")!) : untilDefault.getTime() + DAY;
  const from = p.get("from") ? Date.parse(p.get("from")!) : until - 30 * DAY;
  if (Number.isNaN(from) || Number.isNaN(until) || from >= until)
    return errorResponse(422, "validation_failed", "Check the time window.", [
      { field: "from", issue: "Use ISO 8601 times with from before until." },
    ]);
  const eq = (name: string, value: string | null) => !p.get(name) || p.get(name) === value;
  const simulated = p.get("simulated");
  const records = data.usage.filter((u) => {
    const t = Date.parse(u.occurred_at);
    return (
      t >= from &&
      t < until &&
      eq("agent_id", u.agent?.id ?? null) &&
      eq("team", teamOf(data, u)) &&
      eq("person", personOf(u)) &&
      eq("provider", u.provider) &&
      eq("model", u.model) &&
      eq("source", u.source) &&
      (p.get("assistants_only") !== "true" || u.source !== "native") &&
      eq("basis", basisOf(u)) &&
      (p.get("imported_by") !== "me" || u.imported_by === userId) &&
      (simulated === null || (u.pricing_status === "simulated") === (simulated === "true"))
    );
  });
  return {
    records,
    window: { from: new Date(from).toISOString(), until: new Date(until).toISOString() },
  };
}

function group(key: string, records: MockUsageRecord[]): CostGroup {
  const priced = records.filter((u) => u.cost !== null);
  const total = priced.reduce((s, u) => s + Number(u.cost), 0).toFixed(6);
  const sum = (k: "uncached_input" | "cache_read" | "cache_write" | "output") =>
    records.reduce((s, u) => s + u[k], 0);
  return {
    key,
    records: records.length,
    estimated_records: priced.length,
    provider_reported_records: 0,
    missing_rate_records: records.length - priced.length,
    missing_token_records: 0,
    tokens: {
      input_uncached: sum("uncached_input"),
      cache_read: sum("cache_read"),
      cache_write: sum("cache_write"),
      output: sum("output"),
    },
    costs: priced.length
      ? [{ currency: "USD", estimated: total, provider_reported: "0", total }]
      : [],
  };
}

function keyOf(data: TenantData, u: MockUsageRecord, dimension: (typeof DIMENSIONS)[number]) {
  switch (dimension) {
    case "team":
      return teamOf(data, u);
    case "person":
      return personOf(u);
    case "agent":
      return u.agent?.id ?? "";
    case "date":
      return u.occurred_at.slice(0, 10);
    case "model":
      return `${u.provider}/${u.model}`;
    case "session":
      return u.session_id ?? "";
    default:
      return u[dimension];
  }
}

function costLine(data: TenantData, u: MockUsageRecord): CostLine {
  const basis = basisOf(u);
  return {
    usage_id: u.id,
    occurred_at: u.occurred_at,
    received_at: u.occurred_at,
    priced_at: u.occurred_at,
    source_kind: u.source,
    producer: u.source === "native" ? "runtime" : "ingestion",
    ingested_via: "live",
    provider: u.provider,
    model: u.model,
    agent_id: u.agent?.id ?? null,
    agent_version: u.agent_version,
    run_id: null,
    session_id: null,
    simulated: u.pricing_status === "simulated",
    tokens: {
      input_uncached: u.uncached_input,
      cache_read: u.cache_read,
      cache_write: u.cache_write,
      output: u.output,
      reasoning: null,
    },
    basis,
    amount: u.cost,
    currency: u.cost === null ? null : "USD",
    rate_version: u.rate_version,
    price_version_id: data.priceVersions.find((v) => v.model === u.model)?.id ?? null,
    components: {},
    missing_categories: [],
    unpriced_reason: basis === "unpriced" ? "no_price_version" : null,
    provider_reported_cost: null,
    producer_rate_version: null,
    producer_estimated_cost: null,
    repricing_id: null,
  };
}

function monthStart(now = new Date()): Date {
  return new Date(Date.UTC(now.getUTCFullYear(), now.getUTCMonth(), 1));
}

function withStatus(data: TenantData, b: MockBudget): Budget {
  const start = monthStart();
  const records = data.usage.filter((u) => {
    if (Date.parse(u.occurred_at) < start.getTime()) return false;
    switch (b.scope) {
      case "team":
        return teamOf(data, u) === b.scope_value;
      case "agent":
        return u.agent?.id === b.scope_value;
      case "model":
        return u.model === b.scope_value;
      case "source":
        return u.source === b.scope_value;
      default:
        return true;
    }
  });
  const spend = records.reduce((s, u) => s + Number(u.cost ?? 0), 0);
  const limit = Number(b.monthly_limit);
  const utilization = limit ? (spend / limit) * 100 : 0;
  const crossed = b.thresholds.filter((t) => utilization >= t);
  return {
    ...b,
    current: {
      month: start.toISOString().slice(0, 7),
      spend: spend.toFixed(2),
      remaining: (limit - spend).toFixed(2),
      utilization_percent: utilization.toFixed(1),
      crossed_thresholds: crossed,
      warnings: crossed.map((threshold, i) => ({
        threshold,
        spend: ((limit * threshold) / 100).toFixed(2),
        crossed_at: new Date(start.getTime() + (i + 3) * DAY).toISOString(),
      })),
      missing_rate_records: records.filter((u) => u.cost === null).length,
      missing_token_records: 0,
      other_currency_records: 0,
    },
  };
}

function budgetErrors(body: Partial<BudgetInput>, creating: boolean): Detail[] {
  const details: Detail[] = [];
  if ((creating || body.name !== undefined) && !body.name?.trim())
    details.push({ field: "name", issue: "Enter a name." });
  if (creating || body.monthly_limit != null) {
    if (!DECIMAL.test(body.monthly_limit ?? "") || Number(body.monthly_limit) <= 0)
      details.push({ field: "monthly_limit", issue: "Enter an amount above 0, like 250.00." });
  }
  if (creating || body.thresholds != null) {
    const t = body.thresholds ?? [];
    const valid =
      t.length >= 1 &&
      t.length <= 10 &&
      t.every((x, i) => Number.isInteger(x) && x >= 1 && x <= 1000 && (i === 0 || x > t[i - 1]!));
    if (!valid)
      details.push({
        field: "thresholds",
        issue: "Use 1 to 10 whole percentages between 1 and 1000, in ascending order.",
      });
  }
  if (creating) {
    if (body.currency !== "USD")
      details.push({ field: "currency", issue: "Only USD budgets are supported." });
    if (!SCOPES.includes(body.scope as (typeof SCOPES)[number]))
      details.push({ field: "scope", issue: "Choose a scope." });
    else if (body.scope !== "tenant" && !body.scope_value?.trim())
      details.push({ field: "scope_value", issue: "Choose what this budget covers." });
  }
  return details;
}

export const finopsHandlers = [
  http.get(`${API}/finops/summary`, async ({ request }) => {
    const ctx = await guard("finops.cost.read");
    if (ctx instanceof Response) return ctx;
    const denied = await peopleGuard(new URL(request.url));
    if (denied) return denied;
    const sel = select(ctx.data, new URL(request.url), ctx.userId);
    if (sel instanceof Response) return sel;
    return HttpResponse.json({
      window: sel.window,
      freshness: finopsFreshness(),
      notice: NOTICE,
      totals: group("total", sel.records),
    });
  }),
  http.get(`${API}/finops/breakdown`, async ({ request }) => {
    const ctx = await guard("finops.cost.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const dimension = url.searchParams.get("dimension") as (typeof DIMENSIONS)[number];
    if (!DIMENSIONS.includes(dimension))
      return errorResponse(422, "validation_failed", "Check the breakdown.", [
        { field: "dimension", issue: `Use one of ${DIMENSIONS.join(", ")}.` },
      ]);
    const split = url.searchParams.get("split") as (typeof SPLITS)[number] | null;
    if (split && (!SPLITS.includes(split) || split === dimension))
      return errorResponse(422, "validation_failed", "Check the breakdown.", [
        { field: "split", issue: "Use another dimension than the grouping." },
      ]);
    const denied = await peopleGuard(url);
    if (denied) return denied;
    const sel = select(ctx.data, url, ctx.userId);
    if (sel instanceof Response) return sel;
    const byKey = (records: MockUsageRecord[], dim: (typeof DIMENSIONS)[number]) => {
      const groups = new Map<string, MockUsageRecord[]>();
      for (const u of records) {
        const key = keyOf(ctx.data, u, dim);
        groups.set(key, [...(groups.get(key) ?? []), u]);
      }
      return groups;
    };
    const items: BreakdownItem[] = [...byKey(sel.records, dimension)].map(([key, records]) => ({
      ...group(key, records),
      splits: split ? [...byKey(records, split)].map(([sub, rows]) => group(sub, rows)) : undefined,
    }));
    items.sort((a, b) =>
      dimension === "date"
        ? a.key.localeCompare(b.key)
        : Number(b.costs[0]?.total ?? 0) - Number(a.costs[0]?.total ?? 0) || b.records - a.records,
    );
    return HttpResponse.json({
      dimension,
      split,
      window: sel.window,
      freshness: finopsFreshness(),
      notice: NOTICE,
      items,
    });
  }),
  http.get(`${API}/finops/series`, async ({ request }) => {
    const ctx = await guard("finops.cost.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const p = url.searchParams;
    const granularity = (p.get("granularity") ?? "day") as (typeof GRANULARITIES)[number];
    const dimension = p.get("dimension") as (typeof SPLITS)[number] | null;
    const top = Number(p.get("top") ?? 6);
    if (!GRANULARITIES.includes(granularity) || (dimension && !SPLITS.includes(dimension)))
      return errorResponse(422, "validation_failed", "Check the series.", [
        { field: "granularity", issue: "Use day, week or month." },
      ]);
    const denied = await peopleGuard(url);
    if (denied) return denied;
    const sel = select(ctx.data, url, ctx.userId);
    if (sel instanceof Response) return sel;
    const periods = periodsIn(sel.window, granularity);
    const build = (key: string, records: MockUsageRecord[]): SeriesGroup => {
      const amounts = new Map<string, [number, number]>();
      for (const u of records) {
        const period = periodOf(Date.parse(u.occurred_at), granularity);
        const [n, spent] = amounts.get(period) ?? [0, 0];
        amounts.set(period, [n + 1, spent + Number(u.cost ?? 0)]);
      }
      return {
        key,
        records: records.length,
        unmetered_records: records.filter((u) => u.cost === null).length,
        total: records.reduce((s, u) => s + Number(u.cost ?? 0), 0).toFixed(6),
        points: periods.map((period) => ({
          period,
          records: amounts.get(period)?.[0] ?? 0,
          amount: (amounts.get(period)?.[1] ?? 0).toFixed(6),
        })),
      };
    };
    const groups = new Map<string, MockUsageRecord[]>();
    for (const u of sel.records) {
      const key = dimension ? keyOf(ctx.data, u, dimension) : "total";
      groups.set(key, [...(groups.get(key) ?? []), u]);
    }
    const ranked = [...groups].sort(
      ([ka, a], [kb, b]) =>
        b.reduce((s, u) => s + Number(u.cost ?? 0), 0) -
          a.reduce((s, u) => s + Number(u.cost ?? 0), 0) ||
        b.length - a.length ||
        ka.localeCompare(kb),
    );
    const rest = ranked.slice(top).flatMap(([, records]) => records);
    return HttpResponse.json({
      window: sel.window,
      granularity,
      dimension,
      currency: sel.records.some((u) => u.cost !== null) ? "USD" : null,
      periods,
      series: ranked.slice(0, top).map(([key, records]) => build(key, records)),
      other: rest.length ? build("other", rest) : null,
      other_groups: Math.max(ranked.length - top, 0),
      other_currency_records: 0,
      freshness: finopsFreshness(),
      notice: NOTICE,
    });
  }),
  http.get(`${API}/finops/cost-lines`, async ({ request }) => {
    const ctx = await guard("finops.cost.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const denied = await peopleGuard(url);
    if (denied) return denied;
    const sel = select(ctx.data, url, ctx.userId);
    if (sel instanceof Response) return sel;
    const page = paginate(sel.records, url, 50);
    return HttpResponse.json({
      items: page.items.map((u) => costLine(ctx.data, u)),
      next_cursor: page.next_cursor,
    });
  }),
  http.get(`${API}/finops/price-versions`, async () => {
    const ctx = await guard("finops.price.read");
    if (ctx instanceof Response) return ctx;
    const items = [...ctx.data.priceVersions].sort(
      (a, b) =>
        a.provider.localeCompare(b.provider) ||
        a.model.localeCompare(b.model) ||
        b.effective_from.localeCompare(a.effective_from),
    );
    return HttpResponse.json({ items });
  }),
  http.post(`${API}/finops/price-versions`, async ({ request }) => {
    const ctx = await guard("finops.price.write");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as PriceVersionInput;
    const details: Detail[] = [];
    if (!body.provider?.trim()) details.push({ field: "provider", issue: "Enter a provider." });
    if (!body.model?.trim()) details.push({ field: "model", issue: "Enter a model." });
    if (body.currency !== "USD")
      details.push({ field: "currency", issue: "Only USD prices are supported." });
    if (Number.isNaN(Date.parse(body.effective_from ?? "")))
      details.push({ field: "effective_from", issue: "Enter a date." });
    const rates = body.rates ?? {};
    for (const [category, value] of Object.entries(rates))
      if (value != null && !DECIMAL.test(value))
        details.push({ field: `rates.${category}`, issue: "Enter a decimal like 3.00." });
    if (!Object.values(rates).some((v) => v != null))
      details.push({ field: "rates", issue: "Enter at least one rate." });
    if (details.length)
      return errorResponse(422, "validation_failed", "Check the price version.", details);
    const revision =
      ctx.data.priceVersions.filter((v) => v.provider === body.provider && v.model === body.model)
        .length + 1;
    const now = new Date().toISOString();
    const version: PriceVersion = {
      id: crypto.randomUUID(),
      provider: body.provider.trim(),
      model: body.model.trim(),
      currency: "USD",
      effective_from: new Date(body.effective_from).toISOString(),
      rate_version: `${body.effective_from.slice(0, 10)}-r${revision}`,
      rates: {
        input_uncached: rates.input_uncached ?? null,
        cache_read: rates.cache_read ?? null,
        cache_write: rates.cache_write ?? null,
        output: rates.output ?? null,
      },
      revision,
      unit: "per_million_tokens",
      note: body.note ?? null,
      created_at: now,
      created_by: ctx.userId,
    };
    ctx.data.priceVersions.push(version);
    return HttpResponse.json(version, { status: 201 });
  }),
  http.post(`${API}/finops/repricings`, async ({ request }) => {
    const ctx = await guard("finops.reprice.run");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as RepricingInput;
    const details: Detail[] = [];
    const from = Date.parse(body.from ?? "");
    const until = Date.parse(body.until ?? "");
    if (Number.isNaN(from)) details.push({ field: "from", issue: "Enter a date." });
    if (Number.isNaN(until)) details.push({ field: "until", issue: "Enter a date." });
    else if (until <= from)
      details.push({ field: "until", issue: "Choose an end after the start." });
    if ((body.reason ?? "").trim().length < 3)
      details.push({ field: "reason", issue: "Enter a reason of at least 3 characters." });
    if (details.length)
      return errorResponse(422, "validation_failed", "Check the repricing.", details);
    const examined = ctx.data.usage.filter((r) => {
      const at = Date.parse(r.occurred_at);
      return (
        at >= from &&
        at < until &&
        (!body.provider || r.provider === body.provider) &&
        (!body.model || r.model === body.model)
      );
    }).length;
    const repricing: Repricing = {
      id: crypto.randomUUID(),
      requested_by: ctx.userId,
      reason: body.reason.trim(),
      from: new Date(from).toISOString(),
      until: new Date(until).toISOString(),
      provider: body.provider ?? null,
      model: body.model ?? null,
      examined,
      changed: 0,
      totals: {},
      created_at: new Date().toISOString(),
    };
    return HttpResponse.json(repricing, { status: 201 });
  }),
  http.get(`${API}/finops/budgets`, async ({ request }) => {
    const ctx = await guard("finops.budget.read");
    if (ctx instanceof Response) return ctx;
    const archived = new URL(request.url).searchParams.get("include_archived") === "true";
    const items = ctx.data.budgets
      .filter((b) => archived || b.status === "active")
      .map((b) => withStatus(ctx.data, b));
    return HttpResponse.json({ items, month: monthStart().toISOString().slice(0, 7) });
  }),
  http.post(`${API}/finops/budgets`, async ({ request }) => {
    const ctx = await guard("finops.budget.write");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as BudgetInput;
    const details = budgetErrors(body, true);
    if (details.length)
      return errorResponse(422, "validation_failed", "Check the budget.", details);
    if (ctx.data.budgets.some((b) => b.name === body.name.trim() && b.status === "active"))
      return errorResponse(409, "conflict", "A budget with this name already exists.");
    const now = new Date().toISOString();
    const budget: MockBudget = {
      id: crypto.randomUUID(),
      name: body.name.trim(),
      scope: body.scope,
      scope_value: body.scope === "tenant" ? null : (body.scope_value ?? null),
      currency: "USD",
      monthly_limit: body.monthly_limit,
      thresholds: body.thresholds,
      enforcement: "advisory",
      status: "active",
      created_at: now,
      created_by: ctx.userId,
      updated_at: now,
    };
    ctx.data.budgets.push(budget);
    return HttpResponse.json(withStatus(ctx.data, budget), { status: 201 });
  }),
  http.get(`${API}/finops/budgets/:id`, async ({ params }) => {
    const ctx = await guard("finops.budget.read");
    if (ctx instanceof Response) return ctx;
    const budget = ctx.data.budgets.find((b) => b.id === params.id);
    return budget
      ? HttpResponse.json(withStatus(ctx.data, budget))
      : errorResponse(404, "not_found", "Budget not found.");
  }),
  http.patch(`${API}/finops/budgets/:id`, async ({ params, request }) => {
    const ctx = await guard("finops.budget.write");
    if (ctx instanceof Response) return ctx;
    const budget = ctx.data.budgets.find((b) => b.id === params.id);
    if (!budget) return errorResponse(404, "not_found", "Budget not found.");
    const body = (await request.json()) as BudgetPatch;
    const details = budgetErrors(
      {
        name: body.name ?? undefined,
        monthly_limit: body.monthly_limit ?? undefined,
        thresholds: body.thresholds ?? undefined,
      },
      false,
    );
    if (details.length)
      return errorResponse(422, "validation_failed", "Check the budget.", details);
    if (body.name) budget.name = body.name.trim();
    if (body.monthly_limit) budget.monthly_limit = body.monthly_limit;
    if (body.thresholds) budget.thresholds = body.thresholds;
    if (body.status) budget.status = body.status;
    budget.updated_at = new Date().toISOString();
    return HttpResponse.json(withStatus(ctx.data, budget));
  }),
  http.get(`${API}/finops/allocations`, async () => {
    const ctx = await guard("finops.cost.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json({ items: ctx.data.allocations });
  }),
  http.put(`${API}/finops/allocations/:agentId`, async ({ params, request }) => {
    const ctx = await guard("finops.allocation.write");
    if (ctx instanceof Response) return ctx;
    if (!ctx.data.agents.some((a) => a.id === params.agentId))
      return errorResponse(404, "not_found", "Agent not found.");
    const { team } = (await request.json()) as { team?: string };
    if (!team?.trim())
      return errorResponse(422, "validation_failed", "Check the allocation.", [
        { field: "team", issue: "Enter a team." },
      ]);
    const allocation: Allocation = {
      agent_id: String(params.agentId),
      team: team.trim(),
      updated_at: new Date().toISOString(),
      updated_by: ctx.userId,
    };
    ctx.data.allocations = [
      ...ctx.data.allocations.filter((a) => a.agent_id !== allocation.agent_id),
      allocation,
    ];
    return HttpResponse.json(allocation);
  }),
  http.delete(`${API}/finops/allocations/:agentId`, async ({ params }) => {
    const ctx = await guard("finops.allocation.write");
    if (ctx instanceof Response) return ctx;
    ctx.data.allocations = ctx.data.allocations.filter((a) => a.agent_id !== params.agentId);
    return new HttpResponse(null, { status: 204 });
  }),
  http.get(`${API}/finops/member-teams`, async () => {
    const ctx = await guard("finops.people.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json({
      items: ctx.data.people.map((p) => ({
        user_id: p.id,
        team: p.team,
        updated_by: ctx.data.people[0]!.id,
        updated_at: "2026-11-02T09:00:00Z",
      })),
    });
  }),
  http.put(`${API}/finops/member-teams/:userId`, async ({ params, request }) => {
    const ctx = await guard("finops.allocation.write");
    if (ctx instanceof Response) return ctx;
    const person = ctx.data.people.find((p) => p.id === params.userId);
    if (!person) return errorResponse(404, "not_found", "Person not found.");
    const { team } = (await request.json()) as { team?: string };
    if (!team?.trim())
      return errorResponse(422, "validation_failed", "Check the team.", [
        { field: "team", issue: "Enter a team." },
      ]);
    person.team = team.trim();
    for (const u of ctx.data.usage)
      if (u.source !== "native" && personOf(u) === person.id) u.team = person.team;
    return HttpResponse.json({
      user_id: person.id,
      team: person.team,
      updated_by: ctx.userId,
      updated_at: new Date().toISOString(),
    });
  }),
  http.get(`${API}/observability/overview`, async ({ request }) => {
    const ctx = await guard("observability.read");
    if (ctx instanceof Response) return ctx;
    const sel = select(ctx.data, new URL(request.url), ctx.userId);
    if (sel instanceof Response) return sel;
    const native = sel.records.filter((u) => u.source === "native");
    const runs = native.reduce((s, u) => s + u.events, 0);
    const succeeded = native.reduce((s, u) => s + u.succeeded, 0);
    const latencies = native.map((u) => u.latency_ms).sort((a, b) => a - b);
    const sum = (k: "uncached_input" | "cache_read" | "cache_write" | "output") =>
      sel.records.reduce((s, u) => s + u[k], 0);
    const body: Overview = {
      window: sel.window,
      freshness: {
        as_of: asOf(),
        consumer_last_seen_at: new Date(Date.now() - 60_000).toISOString(),
        last_received_at: asOf(),
        partial: false,
        skipped_days_pending: 0,
      },
      runs: {
        runs,
        succeeded,
        failed: runs - succeeded,
        cancelled: 0,
        timed_out: 0,
        success_rate: runs ? (succeeded / runs).toFixed(4) : null,
        success_rate_denominator: runs,
        p95_latency_ms: latencies.length
          ? latencies[Math.min(latencies.length - 1, Math.floor(latencies.length * 0.95))]!
          : null,
        latency_samples: latencies.length,
      },
      usage: {
        records: sel.records.length,
        simulated_records: sel.records.filter((u) => u.pricing_status === "simulated").length,
        incomplete_records: 0,
        tokens: {
          input_uncached: sum("uncached_input"),
          cache_read: sum("cache_read"),
          cache_write: sum("cache_write"),
          output: sum("output"),
          reasoning: 0,
        },
      },
      sessions: {
        sessions: sel.records
          .filter((u) => u.source !== "native")
          .reduce((s, u) => s + u.events, 0),
        messages: sel.records
          .filter((u) => u.source !== "native")
          .reduce((s, u) => s + u.events * 42, 0),
      },
      sources: SOURCES.map((source) => {
        const records = sel.records.filter((u) => u.source === source);
        const times = records.map((u) => u.occurred_at).sort();
        const last = times.at(-1) ?? null;
        return {
          source,
          records_in_window: records.length,
          first_event_at: times[0] ?? null,
          last_event_at: last,
          last_received_at: last,
          state: !last ? "no_telemetry" : Date.now() - Date.parse(last) < DAY ? "active" : "idle",
        };
      }),
    };
    return HttpResponse.json(body);
  }),
];
