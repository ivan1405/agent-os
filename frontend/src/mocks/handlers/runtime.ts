import { http, HttpResponse } from "msw";
import type { runtime } from "@/lib/api/generated";
import { contractState, digestOf, type Run } from "../data/state";
import { errorResponse, guard, paginate, API } from "../http";
import { invalid } from "./registry";

type RT = runtime.components["schemas"];

const TOOLS: RT["Tool"][] = [
  {
    id: "catalog.search",
    name: "Catalog search",
    description: "Searches a synthetic product catalog seeded for local testing.",
    data: "synthetic_seed",
    input_schema: { type: "object", properties: { query: { type: "string" } } },
    max_results: 5,
    timeout_ms: 2000,
  },
];

const TERMINAL: RT["RunStatus"][] = ["succeeded", "failed", "cancelled", "timed_out"];

export function runSummary(r: Run): RT["RunSummary"] {
  return {
    id: r.id,
    agent_id: r.agent_id,
    agent_version: r.agent_version,
    created_at: r.created_at,
    created_by: r.created_by,
    error_code: r.error_code ?? null,
    execution: r.execution,
    finished_at: r.finished_at,
    latency_ms: r.latency_ms ?? null,
    mode: r.mode,
    started_at: r.started_at,
    status: r.status,
  };
}

/** Deterministic six-decimal cost for live (non-simulated) runs; sample rates, not provider pricing. */
function costOf(input: number, output: number): string {
  return ((input * 3 + output * 15) / 1_000_000).toFixed(6);
}

export const runtimeHandlers = [
  http.get(`${API}/runtime/tools`, async () => {
    const ctx = await guard("runtime.run.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json({ items: TOOLS });
  }),

  http.post(`${API}/runtime/runs`, async ({ request }) => {
    const ctx = await guard("runtime.run.create");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as Partial<RT["RunCreate"]>;
    if (!body.input || typeof body.input !== "object" || Array.isArray(body.input))
      return invalid([{ field: "input", issue: "Send the input as a JSON object." }]);
    const state = contractState(ctx.data);
    const agent = state.agents.find((a) => a.id === body.agent_id);
    if (!agent) return errorResponse(404, "not_found", "Agent not found.");
    if (agent.kind !== "native")
      return errorResponse(
        409,
        "conflict",
        "Only native agents run in Agent OS; this agent runs at its own endpoint.",
      );
    const version = state.versions.get(agent.id)?.find((v) => v.version === body.agent_version);
    if (!version)
      return errorResponse(404, "not_found", `Version ${body.agent_version} not found.`);
    if (version.status !== "published")
      return errorResponse(409, "conflict", `Version ${version.version} was withdrawn.`);
    const provider = version.model?.provider ?? "local";
    const model = version.model?.name ?? "deterministic";
    const simulated = provider === "local";
    const input = JSON.stringify(body.input);
    const text = `${agent.name} v${version.version} (${simulated ? "deterministic local provider" : model}) handled ${Object.keys(body.input).length} input field(s): ${input.slice(0, 160)}`;
    const tokensIn = Math.ceil(input.length / 4) + 120;
    const tokensOut = Math.ceil(text.length / 4);
    const tools = version.tools ?? [];
    const start = Date.now();
    const latency = 420 + (input.length % 300);
    const at = (ms: number) => new Date(start + ms).toISOString();
    const run: Run = {
      id: `run_${crypto.randomUUID().replaceAll("-", "")}`,
      agent_id: agent.id,
      agent_version: version.version,
      mode: body.mode ?? "playground",
      status: "succeeded",
      created_at: at(0),
      created_by: ctx.userId,
      started_at: at(5),
      finished_at: at(latency),
      latency_ms: latency,
      error_code: null,
      execution: {
        provider,
        model,
        digest: version.digest || digestOf(agent.id),
        simulated,
        rate_version: simulated ? null : "2026-12-a",
      },
      input: body.input,
      output: { text },
      error: null,
      steps: [
        {
          seq: 1,
          kind: "model",
          status: "completed",
          provider,
          model,
          started_at: at(5),
          finished_at: at(latency - 60),
          latency_ms: latency - 65,
        },
        ...(tools.length
          ? [
              {
                seq: 2,
                kind: "tool" as const,
                status: "completed" as const,
                tool_id: tools[0],
                started_at: at(latency - 55),
                finished_at: at(latency - 5),
                latency_ms: 50,
              },
            ]
          : []),
      ],
      tool_call_count: tools.length ? 1 : 0,
      usage: {
        currency: "USD",
        estimated_cost: simulated ? null : costOf(tokensIn, tokensOut),
        pricing_status: simulated ? "unpriced" : "priced",
        tokens: { input_uncached: tokensIn, output: tokensOut, cache_read: 0, cache_write: 0 },
        usage_ids: [crypto.randomUUID()],
      },
      cancel_requested: false,
      deadline_at: at(120_000),
    };
    state.runs.unshift(run);
    return HttpResponse.json(run, { status: 202 });
  }),

  http.get(`${API}/runtime/runs`, async ({ request }) => {
    const ctx = await guard("runtime.run.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const q = (key: string) => url.searchParams.get(key);
    const items = contractState(ctx.data)
      .runs.filter(
        (r) =>
          (!q("agent_id") || r.agent_id === q("agent_id")) &&
          (!q("agent_version") || r.agent_version === Number(q("agent_version"))) &&
          (!q("status") || r.status === q("status")),
      )
      .sort((a, b) => b.created_at.localeCompare(a.created_at))
      .map(runSummary);
    return HttpResponse.json(paginate(items, url, 20));
  }),

  http.get(`${API}/runtime/runs/:id`, async ({ params }) => {
    const ctx = await guard("runtime.run.read");
    if (ctx instanceof Response) return ctx;
    const run = contractState(ctx.data).runs.find((r) => r.id === params.id);
    if (!run) return errorResponse(404, "not_found", "Run not found.");
    return HttpResponse.json(run);
  }),

  http.post(`${API}/runtime/runs/:id/cancel`, async ({ params }) => {
    const ctx = await guard("runtime.run.cancel");
    if (ctx instanceof Response) return ctx;
    const run = contractState(ctx.data).runs.find((r) => r.id === params.id);
    if (!run) return errorResponse(404, "not_found", "Run not found.");
    if (TERMINAL.includes(run.status))
      return errorResponse(409, "conflict", "This run already finished.");
    Object.assign(run, {
      status: "cancelled",
      cancel_requested: true,
      finished_at: new Date().toISOString(),
    });
    return HttpResponse.json(runSummary(run), { status: 202 });
  }),
];
