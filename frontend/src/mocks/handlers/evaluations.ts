/** AGENTOS_MOCK_LAYER — contracts/http/evaluations/v1/openapi.yaml. */
import { http, HttpResponse } from "msw";
import type {
  CaseInput,
  Dataset,
  DatasetInput,
  EvalCase,
  EvalRun,
  EvalRunInput,
} from "@/features/evaluations/api";
import { computeCapabilities } from "../capabilities";
import { digestOf, newUuid, versionNumber } from "../data/governance";
import { hash } from "../data/rng";
import { API, errorResponse, guard, paginate } from "../http";

const CHECKS = [
  {
    kind: "exact_match",
    version: 1,
    description:
      "The output text equals the expected text, optionally trimmed and case-insensitive.",
  },
  {
    kind: "structured_fields",
    version: 1,
    description: "Named fields of a JSON object output equal the expected values.",
  },
];

type Issue = EvalRun["results"][number]["issues"][number];

function fieldAt(value: unknown, path: string): unknown {
  return path
    .split(".")
    .reduce<unknown>(
      (node, part) =>
        node && typeof node === "object" ? (node as Record<string, unknown>)[part] : undefined,
      value,
    );
}

function score(check: EvalCase["check"], output: unknown): Issue[] {
  const spec = check.spec as Record<string, unknown>;
  if (check.kind === "exact_match") {
    if (typeof output !== "string") return [{ field: "output", issue: "not_text" }];
    const norm = (t: string) => {
      const trimmed = spec.trim === false ? t : t.trim();
      return spec.case_sensitive === false ? trimmed.toLowerCase() : trimmed;
    };
    return norm(output) === norm(String(spec.expected ?? ""))
      ? []
      : [{ field: "output", issue: "mismatch" }];
  }
  if (!output || typeof output !== "object" || Array.isArray(output))
    return [{ field: "output", issue: "not_json_object" }];
  const fields = (spec.fields ?? {}) as Record<string, unknown>;
  return Object.entries(fields).flatMap(([path, expected]): Issue[] => {
    const actual = fieldAt(output, path);
    if (actual === undefined) return [{ field: path, issue: "missing" }];
    return JSON.stringify(actual) === JSON.stringify(expected)
      ? []
      : [{ field: path, issue: "mismatch" }];
  });
}

export const evaluationHandlers = [
  http.get(`${API}/evaluations/checks`, async () => {
    const ctx = await guard("evaluations.dataset.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json({ items: CHECKS });
  }),
  http.get(`${API}/evaluations/datasets`, async ({ request }) => {
    const ctx = await guard("evaluations.dataset.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const agentId = url.searchParams.get("agent_id");
    const items = ctx.data.datasets.filter((d) => !agentId || d.agent_id === agentId);
    return HttpResponse.json(paginate(items, url, 50));
  }),
  http.post(`${API}/evaluations/datasets`, async ({ request }) => {
    const ctx = await guard("evaluations.dataset.write");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as Partial<DatasetInput>;
    const agent = ctx.data.agents.find((a) => a.id === body.agent_id);
    const name = body.name?.trim();
    if (!agent || !name)
      return errorResponse(422, "validation_failed", "Choose an agent and name the dataset.", [
        { field: agent ? "name" : "agent_id", issue: "Required." },
      ]);
    if (ctx.data.datasets.some((d) => d.agent_id === agent.id && d.name === name))
      return errorResponse(409, "conflict", "This agent already has a dataset with that name.");
    const at = new Date().toISOString();
    const dataset: Dataset = {
      id: newUuid(),
      tenant_id: ctx.tenantId,
      agent_id: agent.id,
      name,
      description: body.description ?? null,
      revision: 1,
      case_count: 0,
      created_by: ctx.userId,
      created_at: at,
      updated_at: at,
    };
    ctx.data.datasets.unshift(dataset);
    return HttpResponse.json(dataset, { status: 201 });
  }),
  http.post(`${API}/evaluations/datasets/:id/cases`, async ({ params, request }) => {
    const ctx = await guard("evaluations.dataset.write");
    if (ctx instanceof Response) return ctx;
    const dataset = ctx.data.datasets.find((d) => d.id === params.id);
    if (!dataset) return errorResponse(404, "not_found", "Dataset not found.");
    const body = (await request.json()) as Partial<CaseInput>;
    const name = body.name?.trim();
    if (!name || body.input === undefined || !body.check)
      return errorResponse(422, "validation_failed", "Each case needs a name, input and check.", [
        { field: name ? "check" : "name", issue: "Required." },
      ]);
    if (ctx.data.cases.some((c) => c.dataset_id === dataset.id && !c.archived && c.name === name))
      return errorResponse(409, "conflict", "The dataset already has a case with that name.");
    const at = new Date().toISOString();
    const created: EvalCase = {
      id: newUuid(),
      dataset_id: dataset.id,
      name,
      input: body.input,
      check: body.check,
      archived: false,
      created_at: at,
    };
    ctx.data.cases.push(created);
    Object.assign(dataset, {
      case_count: dataset.case_count + 1,
      revision: dataset.revision + 1,
      updated_at: at,
    });
    return HttpResponse.json(created, { status: 201 });
  }),
  http.get(`${API}/evaluations/datasets/:id`, async ({ params }) => {
    const ctx = await guard("evaluations.dataset.read");
    if (ctx instanceof Response) return ctx;
    const dataset = ctx.data.datasets.find((d) => d.id === params.id);
    return dataset
      ? HttpResponse.json(dataset)
      : errorResponse(404, "not_found", "Dataset not found.");
  }),
  http.get(`${API}/evaluations/datasets/:id/cases`, async ({ params, request }) => {
    const ctx = await guard("evaluations.dataset.read");
    if (ctx instanceof Response) return ctx;
    if (!ctx.data.datasets.some((d) => d.id === params.id))
      return errorResponse(404, "not_found", "Dataset not found.");
    const archived = new URL(request.url).searchParams.get("include_archived") === "true";
    return HttpResponse.json({
      items: ctx.data.cases.filter((c) => c.dataset_id === params.id && (archived || !c.archived)),
    });
  }),
  http.get(`${API}/evaluations/runs`, async ({ request }) => {
    const ctx = await guard("evaluations.run.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const datasetId = url.searchParams.get("dataset_id");
    const agentId = url.searchParams.get("agent_id");
    const version = url.searchParams.get("agent_version");
    const items = ctx.data.evalRuns.filter(
      (r) =>
        (!datasetId || r.dataset_id === datasetId) &&
        (!agentId || r.agent_id === agentId) &&
        (!version || r.agent_version === Number(version)),
    );
    const page = paginate(items, url, 50);
    return HttpResponse.json({
      items: page.items.map(({ results: _results, ...summary }) => summary),
      next_cursor: page.next_cursor,
    });
  }),
  http.get(`${API}/evaluations/runs/:id`, async ({ params }) => {
    const ctx = await guard("evaluations.run.read");
    if (ctx instanceof Response) return ctx;
    const run = ctx.data.evalRuns.find((r) => r.id === params.id);
    return run ? HttpResponse.json(run) : errorResponse(404, "not_found", "Run not found.");
  }),
  http.post(`${API}/evaluations/runs`, async ({ request }) => {
    const ctx = await guard("evaluations.run.create");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as Partial<EvalRunInput>;
    const dataset = ctx.data.datasets.find((d) => d.id === body.dataset_id);
    if (!dataset)
      return errorResponse(422, "validation_failed", "Choose a dataset.", [
        { field: "dataset_id", issue: "Required." },
      ]);
    const version = body.agent_version;
    if (typeof version !== "number" || !Number.isInteger(version) || version < 1)
      return errorResponse(422, "validation_failed", "Enter a version number.", [
        { field: "agent_version", issue: "Enter a whole number of 1 or more." },
      ]);
    const mode = body.mode ?? "supplied";
    const agent = ctx.data.agents.find((a) => a.id === dataset.agent_id);
    if (mode === "live") {
      const caps = computeCapabilities(ctx.userId, ctx.tenantId);
      const evaluations = caps.modules.find((m) => m.id === "evaluations");
      if (!evaluations?.actions.includes("evaluations.run.live"))
        return errorResponse(403, "forbidden", "Only tenant admins can start live runs.");
      if (!caps.modules.find((m) => m.id === "runtime")?.licensed)
        return errorResponse(403, "module_not_licensed", "Live runs need the Runtime licence.");
      if (body.authorize_live_execution !== true)
        return errorResponse(422, "validation_failed", "Confirm that the agent may run.", [
          { field: "authorize_live_execution", issue: "Confirm to run the agent for each case." },
        ]);
      const published = agent?.versions.some(
        (v) => versionNumber(agent, v.version) === version && v.status !== "withdrawn",
      );
      if (!published)
        return errorResponse(412, "precondition_failed", `Version ${version} is not published.`, [
          { field: "agent_version", issue: "version_not_published" },
        ]);
    }
    const outputs = new Map((body.outputs ?? []).map((o) => [o.case_id, o.output]));
    const active = ctx.data.cases.filter((c) => c.dataset_id === dataset.id && !c.archived);
    const results: EvalRun["results"] = active.map((c) => {
      const base = {
        case_id: c.id,
        case_name: c.name,
        check_kind: c.check.kind,
        check_version: c.check.version,
      };
      if (mode === "live") {
        const ok = hash(`${c.id}:${version}`) % 9 !== 0;
        return {
          ...base,
          status: ok ? ("passed" as const) : ("failed" as const),
          issues: ok ? [] : [{ field: "output", issue: "mismatch" }],
          output_digest: digestOf(`${c.id}:${version}`, hash),
        };
      }
      if (!outputs.has(c.id))
        return {
          ...base,
          status: "errored" as const,
          issues: [{ field: "output", issue: "missing" }],
          output_digest: null,
        };
      const output = outputs.get(c.id);
      const issues = score(c.check, output);
      return {
        ...base,
        status: issues.length ? ("failed" as const) : ("passed" as const),
        issues,
        output_digest: digestOf(output, hash),
      };
    });
    const passed = results.filter((r) => r.status === "passed").length;
    const failed = results.filter((r) => r.status === "failed").length;
    const errored = results.length - passed - failed;
    const now = new Date().toISOString();
    const run: EvalRun = {
      id: newUuid(),
      tenant_id: ctx.tenantId,
      dataset_id: dataset.id,
      dataset_revision: dataset.revision,
      agent_id: dataset.agent_id,
      agent_version: version,
      agent_digest:
        agent?.versions.find((v) => versionNumber(agent, v.version) === version)?.digest ?? null,
      mode,
      outcome: errored ? "error" : failed ? "failed" : "passed",
      total: results.length,
      passed,
      failed,
      errored,
      pass_rate: (results.length ? passed / results.length : 0).toFixed(4),
      created_by: ctx.userId,
      created_at: now,
      completed_at: now,
      results,
    };
    ctx.data.evalRuns.unshift(run);
    return HttpResponse.json(run, { status: 201 });
  }),
];
