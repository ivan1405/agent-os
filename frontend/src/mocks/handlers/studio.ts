import { http, HttpResponse } from "msw";
import { requestApproval, versionNumber } from "../data/governance";
import type { AgentDefinition, DraftSummary } from "@/features/studio/api";
import { errorResponse, guard, authorize, API } from "../http";

export const studioHandlers = [
  http.get(`${API}/models`, async () => {
    const ctx = await authorize("model-gateway.model.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json({
      items: [
        { id: "claude-sonnet-4.5", provider: "Anthropic", live: false },
        { id: "claude-haiku-4.5", provider: "Anthropic", live: false },
        { id: "gpt-5", provider: "OpenAI", live: false },
        { id: "gpt-5-mini", provider: "OpenAI", live: false },
        { id: "local-test-provider", provider: "Agent OS", live: false },
      ],
    });
  }),
  http.get(`${API}/studio/drafts`, async () => {
    const ctx = await guard("studio.draft.read");
    if (ctx instanceof Response) return ctx;
    const items: DraftSummary[] = ctx.data.drafts.map((d) => ({
      id: d.id,
      agent_id: d.agent_id,
      name: d.name,
      team: d.team,
      owner: d.owner,
      draft_version: d.draft_version,
      base_version: d.base_version,
      status: ctx.data.agents.find((a) => a.id === d.agent_id)?.status ?? "draft",
      updated_at: d.updated_at,
    }));
    items.sort((a, b) => b.updated_at.localeCompare(a.updated_at));
    return HttpResponse.json({ items, next_cursor: null });
  }),
  http.post(`${API}/studio/drafts`, async ({ request }) => {
    const ctx = await guard("studio.draft.write");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as { name: string; team: string; description: string };
    if (!body.name?.trim())
      return errorResponse(422, "validation_failed", "Enter a name.", [
        { field: "name", issue: "Required." },
      ]);
    if (ctx.data.agents.some((a) => a.name.toLowerCase() === body.name.trim().toLowerCase())) {
      return errorResponse(409, "conflict", "An agent with that name already exists.", [
        { field: "name", issue: "Already in use." },
      ]);
    }
    const slug = body.name
      .trim()
      .toLowerCase()
      .replace(/[^a-z0-9]+/g, "-");
    const me = ctx.data.members.find((m) => m.user_id === ctx.userId);
    const owner = { id: ctx.userId, name: me?.name ?? "You", team: body.team || "Unassigned" };
    const now = new Date().toISOString();
    const draft = {
      id: `drf_${slug}`,
      agent_id: `agt_${slug}`,
      name: body.name.trim(),
      team: owner.team,
      owner,
      draft_version: "v1",
      base_version: null,
      revision: 1,
      requires_approval: true,
      updated_at: now,
      updated_by: owner.name,
      definition: {
        description: body.description,
        instructions: "",
        model: "gpt-5-mini",
        fallback: "local-test-provider",
        tools: [],
        input_schema: '{ "question": string }',
      },
      saved_cases: [
        {
          id: "case_basic",
          name: "Basic question",
          input: '{\n  "question": "What can you help me with?"\n}',
        },
      ],
    };
    ctx.data.drafts.unshift(draft);
    ctx.data.agents.unshift({
      id: draft.agent_id,
      name: draft.name,
      description: body.description,
      source: "native",
      protocol: null,
      status: "draft",
      owner,
      latest_version: null,
      provider: "OpenAI",
      channels: [],
      tags: [],
      usage_30d: {
        runs: 0,
        cost: "0.00",
        currency: "USD",
        pricing_status: "priced",
        rate_version: null,
      },
      updated_at: now,
      created_at: now,
      endpoint_url: null,
      card_url: null,
      skills: [],
      tools: [],
      versions: [],
      approvals: [],
      draft_id: draft.id,
    });
    return HttpResponse.json(draft, { status: 201 });
  }),
  http.get(`${API}/studio/drafts/:id`, async ({ params }) => {
    const ctx = await guard("studio.draft.read");
    if (ctx instanceof Response) return ctx;
    const draft = ctx.data.drafts.find((d) => d.id === params.id);
    if (!draft) return errorResponse(404, "not_found", "Draft not found.");
    return HttpResponse.json(draft);
  }),
  http.put(`${API}/studio/drafts/:id`, async ({ params, request }) => {
    const ctx = await guard("studio.draft.write");
    if (ctx instanceof Response) return ctx;
    const draft = ctx.data.drafts.find((d) => d.id === params.id);
    if (!draft) return errorResponse(404, "not_found", "Draft not found.");
    const body = (await request.json()) as { revision: number; definition: AgentDefinition };
    if (body.revision !== draft.revision) {
      return errorResponse(
        409,
        "conflict",
        `This draft was saved elsewhere (now revision ${draft.revision}). Reload to get the latest version.`,
      );
    }
    if (!body.definition.instructions.trim()) {
      return errorResponse(422, "validation_failed", "Instructions are required.", [
        { field: "instructions", issue: "Enter instructions." },
      ]);
    }
    const me = ctx.data.members.find((m) => m.user_id === ctx.userId);
    Object.assign(draft, {
      definition: body.definition,
      revision: draft.revision + 1,
      updated_at: new Date().toISOString(),
      updated_by: me?.name ?? "You",
    });
    return HttpResponse.json(draft);
  }),
  http.post(`${API}/studio/drafts/:id/publish`, async ({ params, request }) => {
    const ctx = await guard("studio.draft.publish");
    if (ctx instanceof Response) return ctx;
    const draft = ctx.data.drafts.find((d) => d.id === params.id);
    if (!draft) return errorResponse(404, "not_found", "Draft not found.");
    const body = (await request.json()) as { revision: number };
    if (body.revision !== draft.revision) {
      return errorResponse(
        409,
        "conflict",
        "Save your changes before publishing; the draft changed since you opened it.",
      );
    }
    if (!draft.definition.instructions.trim()) {
      return errorResponse(412, "precondition_failed", "Add instructions before publishing.");
    }
    const agent = ctx.data.agents.find((a) => a.id === draft.agent_id);
    const version = draft.draft_version;
    const digest = `sha256:${Math.random().toString(16).slice(2, 14)}`;
    const now = new Date().toISOString();
    let approvalId: string | null = null;
    if (agent) {
      for (const v of agent.versions) if (v.status === "published") v.status = "superseded";
      agent.versions.unshift({
        version,
        digest,
        status: "published",
        published_at: now,
        published_by: draft.owner.name,
        notes: "Published from Studio.",
      });
      agent.latest_version = version;
      agent.status = "in_review";
      agent.updated_at = now;
      approvalId = requestApproval(ctx.data, ctx.tenantId, {
        agent,
        version: versionNumber(agent, version),
        scope: (agent.channels[0] ?? ctx.data.channels[0]!).id,
        requestedBy: ctx.userId,
        justification: "Published from Studio.",
      }).id;
    }
    draft.base_version = version;
    draft.draft_version = `v${Number(version.slice(1)) + 1}`;
    draft.revision += 1;
    draft.updated_at = now;
    return HttpResponse.json({ version, digest, approval_request_id: approvalId, draft });
  }),
];
