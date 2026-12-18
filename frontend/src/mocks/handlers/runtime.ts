import { http, HttpResponse } from "msw";
import type { RunDetail, StartRunRequest } from "@/features/runtime/api";
import { hash } from "../data/rng";
import { errorResponse, guard, paginate, API } from "../http";

function deterministicOutput(input: unknown, agentName: string): string {
  const text = JSON.stringify(input);
  const h = hash(`${agentName}:${text}`);
  if (agentName === "Invoice Triage" && typeof input === "object" && input) {
    const invoice = String((input as Record<string, unknown>).invoice_text ?? "");
    const po = /PO (\d+)/.exec(invoice)?.[1] ?? null;
    const total = /Total ([A-Z]{3}) ([\d,]+\.\d{2})/.exec(invoice);
    if (!po)
      return JSON.stringify(
        { result: "needs_review", reason: "No purchase order number found on the invoice." },
        null,
        2,
      );
    const mismatch = h % 3 !== 0;
    return JSON.stringify(
      mismatch && total
        ? {
            result: "mismatch",
            reason: `PO ${po} total is ${total[1]} ${(Number(total[2]!.replace(/,/g, "")) - 200).toLocaleString("en-US", { minimumFractionDigits: 2 })} (${total[1]} 200.00 lower)`,
            po_number: po,
          }
        : { result: "match", reason: `Invoice total matches PO ${po}.`, po_number: po },
      null,
      2,
    );
  }
  const first =
    typeof input === "object" && input ? Object.values(input as Record<string, unknown>)[0] : input;
  return JSON.stringify(
    {
      answer: `Deterministic reply ${(h % 9000) + 1000} for: ${String(first).slice(0, 80)}`,
      sources: [],
    },
    null,
    2,
  );
}

export const runtimeHandlers = [
  http.get(`${API}/runs`, async ({ request }) => {
    const ctx = await guard("runtime.run.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const p = url.searchParams;
    const items = ctx.data.runs
      .filter(
        (r) =>
          (!p.get("agent_id") || r.agent_id === p.get("agent_id")) &&
          (!p.get("status") || r.status === p.get("status")) &&
          (!p.get("mode") || r.mode === p.get("mode")) &&
          (!p.get("channel") || r.channel === p.get("channel")),
      )
      .map(({ output: _o, error: _e, steps: _s, ...rest }) => rest);
    return HttpResponse.json({ ...paginate(items, url, 20), total: items.length });
  }),
  http.get(`${API}/runs/:id`, async ({ params }) => {
    const ctx = await guard("runtime.run.read");
    if (ctx instanceof Response) return ctx;
    const run = ctx.data.runs.find((r) => r.id === params.id);
    if (!run) return errorResponse(404, "not_found", "Run not found.");
    return HttpResponse.json(run);
  }),
  http.post(`${API}/runs`, async ({ request }) => {
    const ctx = await guard("runtime.run.create");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as StartRunRequest;
    const agent = ctx.data.agents.find((a) => a.id === body.agent_id);
    if (!agent) return errorResponse(404, "not_found", "Agent not found.");
    const fromDraft = "draft_id" in body.target;
    const draft = fromDraft
      ? ctx.data.drafts.find((d) => d.id === (body.target as { draft_id: string }).draft_id)
      : null;
    const version = fromDraft ? null : (body.target as { version: string }).version;
    let parsed: unknown;
    let error: RunDetail["error"] = null;
    try {
      parsed = JSON.parse(body.input);
    } catch (e) {
      error = {
        code: "invalid_input",
        message: `Input is not valid JSON: ${(e as Error).message}`,
      };
    }
    const h = hash(body.input);
    const inputTokens =
      Math.ceil(body.input.length / 4) +
      Math.ceil((draft?.definition.instructions.length ?? 900) / 4) +
      760;
    const outputTokens = error ? 0 : 60 + (h % 60);
    const toolCalls = error ? 0 : (draft?.definition.tools.filter((t) => t.enabled).length ?? 1);
    const duration = error ? 40 : 420 + (h % 700);
    const run: RunDetail = {
      id: `run_${h.toString(16).slice(0, 6)}`,
      agent_id: agent.id,
      agent_name: agent.name,
      version_label: draft
        ? `Draft ${draft.draft_version} · r${(body.target as { revision: number }).revision}`
        : version!,
      version,
      draft_revision: draft ? (body.target as { revision: number }).revision : null,
      digest: draft ? null : (agent.versions.find((v) => v.version === version)?.digest ?? null),
      channel: "Playground",
      mode: "deterministic",
      model: "local-test-provider",
      status: error ? "failed" : "succeeded",
      started_at: new Date().toISOString(),
      duration_ms: duration,
      input_tokens: inputTokens,
      output_tokens: outputTokens,
      tool_calls: toolCalls,
      cost: "0.00",
      currency: "USD",
      pricing_status: "simulated",
      output: error ? null : deterministicOutput(parsed, agent.name),
      error,
      steps: error
        ? []
        : [
            {
              id: "s1",
              kind: "model",
              name: "local-test-provider",
              status: "ok",
              offset_ms: 0,
              duration_ms: Math.round(duration * 0.5),
              detail: `${inputTokens} input tokens`,
            },
            ...(toolCalls
              ? [
                  {
                    id: "s2",
                    kind: "tool" as const,
                    name: draft?.definition.tools.find((t) => t.enabled)?.name ?? "tool",
                    status: "ok" as const,
                    offset_ms: Math.round(duration * 0.5),
                    duration_ms: Math.round(duration * 0.3),
                    detail: "Seeded sandbox data.",
                  },
                ]
              : []),
            {
              id: "s3",
              kind: "model",
              name: "local-test-provider",
              status: "ok",
              offset_ms: Math.round(duration * 0.8),
              duration_ms: Math.round(duration * 0.2),
              detail: `${outputTokens} output tokens`,
            },
          ],
    };
    ctx.data.runs.unshift(run);
    return HttpResponse.json(run, { status: 201 });
  }),
];
