import { http, HttpResponse } from "msw";
import type { studio } from "@/lib/api/generated";
import {
  contractState,
  validateDraft,
  type Agent,
  type Draft,
  type Publication,
} from "../data/state";
import { errorResponse, guard, paginate, API } from "../http";
import { invalid, publishVersion } from "./registry";

type S = studio.components["schemas"];

export const STUDIO_OPTIONS: S["Options"] = {
  providers: ["local", "openai", "anthropic"],
  local_models: ["deterministic", "sim-small", "sim-large"],
  tools: ["catalog.search"],
  parameters: {
    temperature: { minimum: 0, maximum: 2, integer: false },
    max_output_tokens: { minimum: 1, maximum: 32768, integer: true },
    timeout_ms: { minimum: 100, maximum: 600000, integer: true },
  },
  visibility: ["private", "restricted", "tenant"],
};

const now = () => new Date().toISOString();
const etag = (revision: number) => `"${revision}"`;
const replays = new Map<string, Publication>();

/** Revisions an If-Match header accepts; null for `*`. Weak tags never match. */
function accepted(header: string): Set<number> | null {
  const out = new Set<number>();
  for (const raw of header.split(",")) {
    const tag = raw.trim();
    if (tag === "*") return null;
    const match = /^"(\d+)"$/.exec(tag);
    if (match) out.add(Number(match[1]));
  }
  return out;
}

function stale(header: string | null, draft: Draft, required: boolean): Response | null {
  if (header === null)
    return required
      ? errorResponse(428, "precondition_failed", "Send If-Match with the draft's ETag to edit it.")
      : null;
  const revisions = accepted(header);
  if (revisions && !revisions.has(draft.revision))
    return errorResponse(
      412,
      "precondition_failed",
      `This draft changed since you loaded it; it is now at revision ${draft.revision}.`,
      [{ field: "If-Match", issue: "stale" }],
    );
  return null;
}

const tagged = (draft: Draft, status = 200) =>
  HttpResponse.json(draft, { status, headers: { ETag: etag(draft.revision) } });

const summary = (d: Draft): S["DraftSummary"] => ({
  id: d.id,
  agent_id: d.agent_id,
  name: d.name,
  latest_version: d.latest_version,
  revision: d.revision,
  updated_at: d.updated_at,
  valid: d.validation.valid,
});

const EDITABLE = [
  "name",
  "description",
  "instructions",
  "model",
  "tools",
  "input_schema",
  "test_inputs",
  "visibility",
] as const;

export const studioHandlers = [
  http.get(`${API}/studio/options`, async () => {
    const ctx = await guard("studio.draft.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json(STUDIO_OPTIONS);
  }),

  http.get(`${API}/studio/drafts`, async ({ request }) => {
    const ctx = await guard("studio.draft.read");
    if (ctx instanceof Response) return ctx;
    const drafts = [...contractState(ctx.data).drafts]
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
      .map(summary);
    return HttpResponse.json(paginate(drafts, new URL(request.url)));
  }),

  http.post(`${API}/studio/drafts`, async ({ request }) => {
    const ctx = await guard("studio.draft.write");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as Partial<S["DraftCreate"]>;
    if (!body.name?.trim()) return invalid([{ field: "name", issue: "Enter a name." }]);
    const at = now();
    const draft: Draft = {
      id: crypto.randomUUID(),
      agent_id: null,
      name: body.name.trim(),
      description: body.description ?? "",
      instructions: body.instructions ?? "",
      model: body.model ?? { provider: "local", model: "deterministic" },
      tools: body.tools ?? [],
      input_schema: body.input_schema ?? null,
      test_inputs: body.test_inputs ?? [],
      visibility: body.visibility ?? "private",
      latest_version: null,
      revision: 1,
      validation: { valid: false, problems: [] },
      created_at: at,
      created_by: ctx.userId,
      updated_at: at,
      updated_by: ctx.userId,
    };
    draft.validation = validateDraft(draft);
    contractState(ctx.data).drafts.push(draft);
    return tagged(draft, 201);
  }),

  http.get(`${API}/studio/drafts/:id`, async ({ params }) => {
    const ctx = await guard("studio.draft.read");
    if (ctx instanceof Response) return ctx;
    const draft = contractState(ctx.data).drafts.find((d) => d.id === params.id);
    if (!draft) return errorResponse(404, "not_found", "Draft not found.");
    return tagged(draft);
  }),

  http.patch(`${API}/studio/drafts/:id`, async ({ params, request }) => {
    const ctx = await guard("studio.draft.write");
    if (ctx instanceof Response) return ctx;
    const draft = contractState(ctx.data).drafts.find((d) => d.id === params.id);
    if (!draft) return errorResponse(404, "not_found", "Draft not found.");
    const conflict = stale(request.headers.get("If-Match"), draft, true);
    if (conflict) return conflict;
    const body = (await request.json()) as S["DraftPatch"];
    if (body.name !== undefined && !body.name.trim())
      return invalid([{ field: "name", issue: "Enter a name." }]);
    for (const key of EDITABLE)
      if (body[key] !== undefined) Object.assign(draft, { [key]: body[key] });
    draft.revision += 1;
    draft.updated_at = now();
    draft.updated_by = ctx.userId;
    draft.validation = validateDraft(draft);
    return tagged(draft);
  }),

  http.post(`${API}/studio/drafts/:id/validate`, async ({ params }) => {
    const ctx = await guard("studio.draft.read");
    if (ctx instanceof Response) return ctx;
    const draft = contractState(ctx.data).drafts.find((d) => d.id === params.id);
    if (!draft) return errorResponse(404, "not_found", "Draft not found.");
    draft.validation = validateDraft(draft);
    return HttpResponse.json({ revision: draft.revision, ...draft.validation });
  }),

  http.post(`${API}/studio/drafts/:id/publish`, async ({ params, request }) => {
    const ctx = await guard("studio.draft.publish");
    if (ctx instanceof Response) return ctx;
    const state = contractState(ctx.data);
    const draft = state.drafts.find((d) => d.id === params.id);
    if (!draft) return errorResponse(404, "not_found", "Draft not found.");
    const key = request.headers.get("Idempotency-Key");
    if (!key)
      return errorResponse(400, "bad_request", "Send an Idempotency-Key to publish.", [
        { field: "Idempotency-Key", issue: "required" },
      ]);
    const replayed = replays.get(`${draft.id}:${key}`);
    if (replayed) return HttpResponse.json(replayed);
    const conflict = stale(request.headers.get("If-Match"), draft, false);
    if (conflict) return conflict;
    draft.validation = validateDraft(draft);
    if (!draft.validation.valid)
      return errorResponse(
        422,
        "validation_failed",
        "Fix the draft's problems before publishing.",
        draft.validation.problems,
      );
    const at = now();
    let agent = state.agents.find((a) => a.id === draft.agent_id);
    if (!agent) {
      agent = {
        id: crypto.randomUUID(),
        tenant_id: state.tenantId,
        kind: "native",
        name: draft.name,
        description: draft.description || draft.name,
        owner_id: ctx.userId,
        team: null,
        tags: [],
        capabilities: [],
        provider: null,
        protocol: null,
        endpoint_url: null,
        visibility: draft.visibility,
        lifecycle: "active",
        execution: { mode: "hosted", endpoint_verified: false },
        provenance: { source: "studio", registered_by: ctx.userId, untrusted_fields: [] },
        latest_version: null,
        revision: 1,
        created_at: at,
        updated_at: at,
      } satisfies Agent;
      state.agents.push(agent);
    } else {
      agent.name = draft.name;
      agent.description = draft.description || draft.name;
    }
    const version = publishVersion(state, agent, {
      source: "studio",
      published_by: ctx.userId,
      model: draft.model ? { provider: draft.model.provider, name: draft.model.model } : null,
      tools: draft.tools,
      capabilities: [],
    });
    const publication: Publication = {
      agent_id: agent.id,
      digest: version.digest,
      draft_id: draft.id,
      draft_revision: draft.revision,
      kind: "publish",
      published_at: version.published_at,
      published_by: ctx.userId,
      reverted_from: null,
      version: version.version,
    };
    draft.agent_id = agent.id;
    draft.latest_version = version.version;
    state.publications.unshift(publication);
    replays.set(`${draft.id}:${key}`, publication);
    return HttpResponse.json(publication, { status: 201 });
  }),

  http.get(`${API}/studio/drafts/:id/versions`, async ({ params, request }) => {
    const ctx = await guard("studio.draft.read");
    if (ctx instanceof Response) return ctx;
    const state = contractState(ctx.data);
    if (!state.drafts.some((d) => d.id === params.id))
      return errorResponse(404, "not_found", "Draft not found.");
    const items = state.publications
      .filter((p) => p.draft_id === params.id)
      .sort((a, b) => b.version - a.version);
    return HttpResponse.json(paginate(items, new URL(request.url)));
  }),
];
