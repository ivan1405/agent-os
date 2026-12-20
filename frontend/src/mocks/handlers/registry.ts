import { http, HttpResponse } from "msw";
import type { registry } from "@/lib/api/generated";
import { roleIn } from "../capabilities";
import { duplicateClusters, similarAgents } from "../data/registrySimilarity";
import {
  contractState,
  digestOf,
  type Agent,
  type AgentVersion,
  type CardImport,
  type ContractState,
} from "../data/state";
import { errorResponse, guard, matches, paginate, API, type Ctx } from "../http";

type R = registry.components["schemas"];
type Problem = { field: string; issue: string };

const TAG = /^[a-z0-9][a-z0-9-]{0,39}$/;
const now = () => new Date().toISOString();

export function invalid(details: Problem[]) {
  return errorResponse(422, "validation_failed", "Check the highlighted fields.", details);
}

/** The caller's effective access, as the registry adds it to public responses. */
export function withAccess(a: Agent, ctx: Ctx): Agent {
  const role = roleIn(ctx.userId, ctx.tenantId);
  const grant = contractState(ctx.data).agentGrants.get(a.id)?.get(ctx.userId);
  const view = visibleTo(a, ctx);
  const manage =
    view &&
    (role === "admin" || (role === "builder" && (a.owner_id === ctx.userId || grant === "manage")));
  return {
    ...a,
    access: {
      view,
      launch:
        a.kind !== "assistant" &&
        view &&
        (a.lifecycle === "active" || a.lifecycle === "deprecated") &&
        a.latest_version !== null,
      manage,
      publish: a.kind !== "assistant" && manage && a.lifecycle !== "retired",
    },
  };
}

function visibleTo(agent: Agent, ctx: Ctx) {
  if (agent.tenant_id !== ctx.tenantId) return false;
  const grant = contractState(ctx.data).agentGrants.get(agent.id)?.get(ctx.userId);
  return (
    roleIn(ctx.userId, ctx.tenantId) === "admin" ||
    agent.owner_id === ctx.userId ||
    agent.visibility === "tenant" ||
    grant === "manage" ||
    (agent.visibility === "restricted" && grant !== undefined)
  );
}

const visibleAgents = (ctx: Ctx) =>
  contractState(ctx.data).agents.filter((agent) => visibleTo(agent, ctx));
const validLimit = (n: unknown) =>
  typeof n === "number" && Number.isInteger(n) && n >= 1 && n <= 100;
const queryLimit = (request: Request, fallback: number) => {
  const raw = new URL(request.url).searchParams.get("limit");
  return raw === null ? fallback : Number(raw);
};
const badLimit = () => invalid([{ field: "limit", issue: "Use a whole number from 1 to 100." }]);
const missingAgent = () => errorResponse(404, "not_found", "Agent not found.");

/** Appends an immutable version, as the registry does for Studio and external publishes. */
export function publishVersion(
  state: ContractState,
  agent: Agent,
  fields: Pick<AgentVersion, "source" | "published_by" | "model" | "tools" | "capabilities">,
): AgentVersion {
  const list = state.versions.get(agent.id) ?? [];
  const version = (list[0]?.version ?? 0) + 1;
  const at = now();
  const created: AgentVersion = {
    agent_id: agent.id,
    version,
    digest: digestOf(`${agent.id}:${version}:${at}`),
    status: "published",
    published_at: at,
    withdrawn_at: null,
    ...fields,
  };
  state.versions.set(agent.id, [created, ...list]);
  agent.latest_version = version;
  if (agent.lifecycle === "draft") agent.lifecycle = "active";
  agent.updated_at = at;
  agent.revision += 1;
  return created;
}

function registrationProblems(body: Partial<R["AgentRegistration"]>): Problem[] {
  const problems: Problem[] = [];
  if (!body.name?.trim()) problems.push({ field: "name", issue: "Enter a name." });
  if (!body.description?.trim())
    problems.push({ field: "description", issue: "Enter a description." });
  if (body.kind !== "external" && body.kind !== "partner" && body.kind !== "assistant")
    problems.push({ field: "kind", issue: "Choose external, partner or assistant." });
  if (body.endpoint_url && !/^https:\/\//.test(body.endpoint_url))
    problems.push({ field: "endpoint_url", issue: "Use an https:// URL." });
  const badTag = (body.tags ?? []).find((t) => !TAG.test(t));
  if (badTag)
    problems.push({
      field: "tags",
      issue: `"${badTag}" must be lowercase letters, digits or hyphens.`,
    });
  return problems;
}

interface AgentCard {
  name?: unknown;
  description?: unknown;
  url?: unknown;
  version?: unknown;
  protocolVersion?: unknown;
  documentationUrl?: unknown;
  provider?: { organization?: unknown; url?: unknown };
  capabilities?: { streaming?: unknown };
  skills?: { id?: unknown; name?: unknown; description?: unknown; tags?: unknown }[];
  securitySchemes?: Record<string, unknown>;
  signatures?: unknown[];
}

const str = (value: unknown) => (typeof value === "string" ? value : "");

function proposalOf(card: AgentCard): { proposal: R["CardProposal"]; warnings: Problem[] } {
  const skills = (Array.isArray(card.skills) ? card.skills : []).map((s, i) => ({
    id: str(s.id) || `skill-${i + 1}`,
    name: str(s.name) || `Skill ${i + 1}`,
    description: str(s.description),
    tags: Array.isArray(s.tags) ? s.tags.filter((t): t is string => typeof t === "string") : [],
  }));
  const url = str(card.url);
  const schemes = Object.keys(card.securitySchemes ?? {});
  const warnings: Problem[] = [];
  if (!url.startsWith("https://"))
    warnings.push({ field: "url", issue: "The endpoint does not use HTTPS." });
  if (!schemes.length)
    warnings.push({ field: "securitySchemes", issue: "The card declares no authentication." });
  if (!card.signatures?.length)
    warnings.push({
      field: "signatures",
      issue: "The card is not signed; treat it as unverified.",
    });
  return {
    warnings,
    proposal: {
      name: str(card.name),
      description: str(card.description),
      provider: str(card.provider?.organization) || null,
      provider_url: str(card.provider?.url) || null,
      documentation_url: str(card.documentationUrl) || null,
      endpoint: { url, protocol: "a2a", protocol_version: str(card.protocolVersion) || null },
      external_version: str(card.version),
      skills,
      capabilities: skills.map((s) => s.id),
      tags: [...new Set(skills.flatMap((s) => s.tags.map((t) => t.toLowerCase())))]
        .filter((t) => TAG.test(t))
        .slice(0, 20),
      streaming: card.capabilities?.streaming === true,
      security_schemes: schemes,
    },
  };
}

export const registryHandlers = [
  http.get(`${API}/registry/agents`, async ({ request }) => {
    const ctx = await guard("registry.agents.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const q = (key: string) => url.searchParams.get(key);
    const items = visibleAgents(ctx)
      .filter(
        (a) =>
          matches(
            `${a.name} ${a.description} ${a.tags.join(" ")} ${a.capabilities.join(" ")}`,
            q("q"),
          ) &&
          (q("kind") ? a.kind === q("kind") : a.kind !== "assistant") &&
          (!q("team") || a.team?.toLowerCase() === q("team")?.toLowerCase()) &&
          (!q("tag") || a.tags.includes(q("tag")!)) &&
          (!q("lifecycle") || a.lifecycle === q("lifecycle")) &&
          (!q("visibility") || a.visibility === q("visibility")) &&
          (!q("owner_id") || a.owner_id === q("owner_id")),
      )
      .sort((a, b) => a.name.localeCompare(b.name))
      .map((a) => withAccess(a, ctx));
    return HttpResponse.json(paginate(items, url));
  }),

  http.post(`${API}/registry/agents`, async ({ request }) => {
    const ctx = await guard("registry.agents.register");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as Partial<R["AgentRegistration"]>;
    const problems = registrationProblems(body);
    if (problems.length) return invalid(problems);
    const state = contractState(ctx.data);
    const at = now();
    const agent: Agent = {
      id: crypto.randomUUID(),
      tenant_id: state.tenantId,
      kind: body.kind!,
      name: body.name!.trim(),
      description: body.description!.trim(),
      owner_id: body.owner_id ?? ctx.userId,
      team: body.team?.trim() || null,
      tags: body.tags ?? [],
      capabilities: body.capabilities ?? [],
      provider: body.provider?.trim() || null,
      protocol: body.protocol ?? null,
      endpoint_url: body.endpoint_url || null,
      visibility: body.visibility ?? "private",
      lifecycle: body.lifecycle ?? "active",
      execution: { mode: "external", endpoint_verified: false },
      provenance: { source: "manual", registered_by: ctx.userId, untrusted_fields: [] },
      latest_version: null,
      revision: 1,
      created_at: at,
      updated_at: at,
    };
    state.agents.push(agent);
    state.versions.set(agent.id, []);
    return HttpResponse.json(withAccess(agent, ctx), { status: 201 });
  }),

  http.post(`${API}/registry/agents/similar`, async ({ request }) => {
    const ctx = await guard("registry.agents.read");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json().catch(() => null)) as Partial<
      R["SimilarAgentsQuery"]
    > | null;
    if (!body || typeof body !== "object" || Array.isArray(body))
      return invalid([{ field: "body", issue: "Enter agent metadata." }]);
    if (body.limit !== undefined && !validLimit(body.limit)) return badLimit();
    if (
      (body.name !== undefined && (typeof body.name !== "string" || body.name.length > 120)) ||
      (body.description !== undefined &&
        (typeof body.description !== "string" || body.description.length > 2000)) ||
      (body.capabilities !== undefined &&
        (!Array.isArray(body.capabilities) ||
          body.capabilities.length > 50 ||
          body.capabilities.some(
            (value) => typeof value !== "string" || !value.length || value.length > 60,
          ))) ||
      (body.tags !== undefined &&
        (!Array.isArray(body.tags) ||
          body.tags.length > 20 ||
          new Set(body.tags).size !== body.tags.length ||
          body.tags.some((value) => typeof value !== "string" || !TAG.test(value))))
    )
      return invalid([{ field: "body", issue: "Review the search metadata." }]);
    const items = similarAgents(
      body,
      visibleAgents(ctx)
        .filter((agent) => agent.kind !== "assistant")
        .map((agent) => withAccess(agent, ctx)),
    );
    return HttpResponse.json({ items } satisfies R["SimilarAgentList"]);
  }),

  http.get(`${API}/registry/agents/:id/similar`, async ({ params, request }) => {
    const ctx = await guard("registry.agents.read");
    if (ctx instanceof Response) return ctx;
    const limit = queryLimit(request, 5);
    if (!validLimit(limit)) return badLimit();
    const candidates = visibleAgents(ctx);
    const agent = candidates.find((candidate) => candidate.id === params.id);
    if (!agent) return missingAgent();
    const items =
      agent.kind === "assistant"
        ? []
        : similarAgents(
            { ...agent, exclude_agent_id: agent.id, limit },
            candidates
              .filter((candidate) => candidate.kind !== "assistant")
              .map((candidate) => withAccess(candidate, ctx)),
          );
    return HttpResponse.json({ items } satisfies R["SimilarAgentList"]);
  }),

  http.get(`${API}/registry/duplicates`, async ({ request }) => {
    const ctx = await guard("registry.agents.read");
    if (ctx instanceof Response) return ctx;
    const limit = queryLimit(request, 20);
    if (!validLimit(limit)) return badLimit();
    const items = duplicateClusters(
      visibleAgents(ctx)
        .filter((agent) => agent.kind !== "assistant")
        .map((agent) => withAccess(agent, ctx)),
      limit,
    );
    return HttpResponse.json({
      items,
      total_agents_in_clusters: items.reduce((total, cluster) => total + cluster.agents.length, 0),
    } satisfies R["DuplicateClusterList"]);
  }),

  http.get(`${API}/registry/agents/:id`, async ({ params }) => {
    const ctx = await guard("registry.agents.read");
    if (ctx instanceof Response) return ctx;
    const agent = visibleAgents(ctx).find((a) => a.id === params.id);
    if (!agent) return missingAgent();
    return HttpResponse.json(withAccess(agent, ctx));
  }),

  http.patch(`${API}/registry/agents/:id`, async ({ params, request }) => {
    const ctx = await guard("registry.agents.manage");
    if (ctx instanceof Response) return ctx;
    const agent = contractState(ctx.data).agents.find((a) => a.id === params.id);
    if (!agent) return errorResponse(404, "not_found", "Agent not found.");
    if (!withAccess(agent, ctx).access?.manage)
      return errorResponse(403, "forbidden", "You do not manage this agent.");
    const match = request.headers.get("If-Match");
    if (match && match !== `"${agent.revision}"`)
      return errorResponse(412, "precondition_failed", "The agent was updated.");
    const { visibility } = (await request.json()) as R["AgentUpdate"];
    if (!visibility || !["private", "restricted", "tenant"].includes(visibility))
      return invalid([{ field: "visibility", issue: "Choose a valid visibility." }]);
    Object.assign(agent, { visibility, revision: agent.revision + 1, updated_at: now() });
    return HttpResponse.json(withAccess(agent, ctx));
  }),

  http.get(`${API}/registry/agents/:id/versions`, async ({ params, request }) => {
    const ctx = await guard("registry.agents.read");
    if (ctx instanceof Response) return ctx;
    const state = contractState(ctx.data);
    if (!visibleAgents(ctx).some((a) => a.id === params.id)) return missingAgent();
    return HttpResponse.json(
      paginate(state.versions.get(String(params.id)) ?? [], new URL(request.url)),
    );
  }),

  http.post(`${API}/registry/agents/:id/versions`, async ({ params, request }) => {
    const ctx = await guard("registry.versions.publish");
    if (ctx instanceof Response) return ctx;
    const state = contractState(ctx.data);
    const agent = state.agents.find((a) => a.id === params.id);
    if (!agent || !visibleTo(agent, ctx))
      return errorResponse(404, "not_found", "Agent not found.");
    if (!withAccess(agent, ctx).access?.publish)
      return errorResponse(403, "forbidden", "You cannot publish versions for this agent.");
    if (agent.kind === "native")
      return errorResponse(409, "conflict", "Native agents are published from Studio.");
    const body = (await request.json().catch(() => ({}))) as R["ExternalVersionRequest"];
    const endpoint =
      body.endpoint ??
      (agent.endpoint_url && agent.protocol
        ? { url: agent.endpoint_url, protocol: agent.protocol }
        : null);
    const version = publishVersion(state, agent, {
      source: agent.provenance.source === "a2a_card" ? "a2a_card" : "manual",
      published_by: ctx.userId,
      model: null,
      tools: [],
      capabilities: body.capabilities ?? agent.capabilities,
    });
    return HttpResponse.json(
      {
        ...version,
        tenant_id: state.tenantId,
        snapshot: {
          capabilities: version.capabilities ?? [],
          endpoint,
          external_version: body.external_version ?? null,
          has_instructions: false,
          input_schema: null,
          model: null,
          pricing_ref: null,
          tools: [],
        },
      },
      { status: 201 },
    );
  }),

  http.get(`${API}/registry/imports`, async ({ request }) => {
    const ctx = await guard("registry.imports.manage");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const status = url.searchParams.get("status");
    const items = contractState(ctx.data).imports.filter((i) => !status || i.status === status);
    return HttpResponse.json(paginate(items, url));
  }),

  http.post(`${API}/registry/imports/a2a`, async ({ request }) => {
    const ctx = await guard("registry.imports.manage");
    if (ctx instanceof Response) return ctx;
    const form = await request.formData().catch(() => null);
    const file = form?.get("file");
    if (!file || typeof file === "string")
      return invalid([{ field: "file", issue: "Attach the Agent Card JSON file." }]);
    const text = await file.text();
    let card: AgentCard;
    try {
      card = JSON.parse(text) as AgentCard;
    } catch {
      return invalid([{ field: "file", issue: "The file is not valid JSON." }]);
    }
    const problems: Problem[] = [];
    if (!str(card.name)) problems.push({ field: "name", issue: "The card has no name." });
    if (!str(card.url)) problems.push({ field: "url", issue: "The card has no endpoint URL." });
    if (problems.length) return invalid(problems);
    const { proposal, warnings } = proposalOf(card);
    const state = contractState(ctx.data);
    const created: CardImport = {
      id: crypto.randomUUID(),
      tenant_id: state.tenantId,
      status: "pending_review",
      card_digest: digestOf(text),
      proposal,
      warnings,
      created_by: ctx.userId,
      created_at: now(),
      decided_by: null,
      decided_at: null,
      agent_id: null,
    };
    state.imports.unshift(created);
    return HttpResponse.json(created, { status: 201 });
  }),

  http.get(`${API}/registry/imports/:id`, async ({ params }) => {
    const ctx = await guard("registry.imports.manage");
    if (ctx instanceof Response) return ctx;
    const found = contractState(ctx.data).imports.find((i) => i.id === params.id);
    if (!found) return errorResponse(404, "not_found", "Import not found.");
    return HttpResponse.json(found);
  }),

  http.post(`${API}/registry/imports/:id/approve`, async ({ params, request }) => {
    const ctx = await guard("registry.imports.manage");
    if (ctx instanceof Response) return ctx;
    const state = contractState(ctx.data);
    const found = state.imports.find((i) => i.id === params.id);
    if (!found) return errorResponse(404, "not_found", "Import not found.");
    if (found.status !== "pending_review")
      return errorResponse(409, "conflict", "This import was already decided.");
    const body = (await request.json()) as Partial<R["ImportApproval"]>;
    const p = found.proposal;
    const at = now();
    const agent: Agent = {
      id: crypto.randomUUID(),
      tenant_id: state.tenantId,
      kind: body.kind ?? "external",
      name: body.name?.trim() || p.name,
      description: body.description?.trim() || p.description,
      owner_id: body.owner_id ?? ctx.userId,
      team: body.team?.trim() || null,
      tags: body.tags ?? p.tags ?? [],
      capabilities: p.capabilities,
      provider: p.provider,
      protocol: p.endpoint?.protocol ?? "a2a",
      endpoint_url: p.endpoint?.url ?? null,
      visibility: body.visibility ?? "private",
      lifecycle: "active",
      execution: { mode: "external", endpoint_verified: false },
      provenance: {
        source: "a2a_card",
        card_digest: found.card_digest,
        import_id: found.id,
        registered_by: ctx.userId,
        untrusted_fields: ["description", "capabilities", "endpoint_url"],
      },
      latest_version: null,
      revision: 1,
      created_at: at,
      updated_at: at,
    };
    state.agents.push(agent);
    state.versions.set(agent.id, []);
    if (body.publish_version)
      publishVersion(state, agent, {
        source: "a2a_card",
        published_by: ctx.userId,
        model: null,
        tools: [],
        capabilities: p.capabilities,
      });
    Object.assign(found, {
      status: "registered",
      decided_by: ctx.userId,
      decided_at: at,
      agent_id: agent.id,
    });
    return HttpResponse.json({ import: found, agent: withAccess(agent, ctx) }, { status: 201 });
  }),

  http.post(`${API}/registry/imports/:id/reject`, async ({ params }) => {
    const ctx = await guard("registry.imports.manage");
    if (ctx instanceof Response) return ctx;
    const found = contractState(ctx.data).imports.find((i) => i.id === params.id);
    if (!found) return errorResponse(404, "not_found", "Import not found.");
    if (found.status !== "pending_review")
      return errorResponse(409, "conflict", "This import was already decided.");
    Object.assign(found, { status: "rejected", decided_by: ctx.userId, decided_at: now() });
    return HttpResponse.json(found);
  }),
];
