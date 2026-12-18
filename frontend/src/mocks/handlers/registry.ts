import { http, HttpResponse } from "msw";
import type {
  AgentCardPreview,
  AgentDetail,
  AgentSummary,
  RegisterAgentRequest,
} from "@/features/registry/api";
import type { registry } from "@/lib/api/generated";
import { errorResponse, guard, matches, paginate, API } from "../http";

type RegistryAgent = registry.components["schemas"]["Agent"];

const LIFECYCLE: Record<AgentDetail["status"], RegistryAgent["lifecycle"]> = {
  draft: "draft",
  in_review: "draft",
  eval_failed: "draft",
  approved: "active",
  withdrawn: "retired",
};

/** The seeded agent as contracts/http/registry/v1 returns it. */
export function registryAgent(a: AgentDetail, tenantId: string): RegistryAgent {
  const version = a.latest_version ? Number.parseInt(a.latest_version.replace(/^v/, ""), 10) : NaN;
  return {
    id: a.id,
    tenant_id: tenantId,
    name: a.name,
    description: a.description,
    kind: a.source,
    protocol: a.protocol === "openapi" ? "rest" : a.protocol,
    lifecycle: LIFECYCLE[a.status],
    visibility: "tenant",
    owner_id: a.owner.id,
    team: a.owner.team,
    provider: a.provider,
    endpoint_url: a.endpoint_url,
    tags: a.tags,
    capabilities: a.skills.map((s) => s.id),
    latest_version: Number.isNaN(version) ? null : version,
    execution: {
      mode: a.source === "native" ? "hosted" : "external",
      endpoint_verified: a.source !== "native" && Boolean(a.endpoint_url),
    },
    provenance: {
      source: a.source === "native" ? "studio" : a.card_url ? "a2a_card" : "manual",
      registered_by: a.owner.id,
      untrusted_fields: [],
    },
    revision: 1,
    created_at: a.created_at,
    updated_at: a.updated_at,
  };
}

function summary(agent: AgentDetail): AgentSummary {
  const {
    id,
    name,
    description,
    source,
    protocol,
    status,
    owner,
    latest_version,
    provider,
    channels,
    tags,
    usage_30d,
    updated_at,
  } = agent;
  return {
    id,
    name,
    description,
    source,
    protocol,
    status,
    owner,
    latest_version,
    provider,
    channels,
    tags,
    usage_30d,
    updated_at,
  };
}

const SORTS: Record<string, (a: AgentDetail, b: AgentDetail) => number> = {
  name: (a, b) => a.name.localeCompare(b.name),
  "-runs": (a, b) => (b.usage_30d?.runs ?? 0) - (a.usage_30d?.runs ?? 0),
  "-cost": (a, b) => Number(b.usage_30d?.cost ?? -1) - Number(a.usage_30d?.cost ?? -1),
  "-updated": (a, b) => b.updated_at.localeCompare(a.updated_at),
};

export const registryHandlers = [
  http.get(`${API}/registry/agents`, async ({ request }) => {
    const ctx = await guard("registry.agents.read");
    if (ctx instanceof Response) return ctx;
    const items = ctx.data.agents.map((a) => registryAgent(a, ctx.tenantId));
    return HttpResponse.json(paginate(items, new URL(request.url), 50));
  }),
  http.get(`${API}/agents/facets`, async () => {
    const ctx = await guard("registry.agents.read");
    if (ctx instanceof Response) return ctx;
    const agents = ctx.data.agents;
    return HttpResponse.json({
      counts: {
        all: agents.length,
        native: agents.filter((a) => a.source === "native").length,
        external: agents.filter((a) => a.source === "external").length,
        partner: agents.filter((a) => a.source === "partner").length,
        mine: agents.filter((a) => a.owner.id === ctx.userId).length,
      },
      teams: [...new Set(agents.map((a) => a.owner.team))].sort(),
      channels: ctx.data.channels.map(({ id, kind, name }) => ({ id, kind, name })),
      providers: [
        ...new Set(agents.map((a) => a.provider).filter((p): p is string => Boolean(p))),
      ].sort(),
    });
  }),
  http.get(`${API}/agents`, async ({ request }) => {
    const ctx = await guard("registry.agents.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const p = url.searchParams;
    let items = ctx.data.agents.filter(
      (a) =>
        matches(`${a.name} ${a.description} ${a.tags.join(" ")} ${a.owner.name}`, p.get("q")) &&
        (!p.get("source") || a.source === p.get("source")) &&
        (p.get("owner") !== "me" || a.owner.id === ctx.userId) &&
        (!p.get("team") || a.owner.team === p.get("team")) &&
        (!p.get("status") || a.status === p.get("status")) &&
        (!p.get("channel") || a.channels.some((c) => c.id === p.get("channel"))) &&
        (!p.get("provider") || a.provider === p.get("provider")),
    );
    const sort = SORTS[p.get("sort") ?? ""];
    if (sort) items = [...items].sort(sort);
    const page = paginate(items.map(summary), url, 8);
    return HttpResponse.json({ ...page, total: items.length });
  }),
  http.post(`${API}/agents/card-preview`, async ({ request }) => {
    const ctx = await guard("registry.agents.register");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json().catch(() => ({}))) as { url?: string; card?: unknown };
    let card: Record<string, unknown>;
    let sourceUrl = "";
    if (body.url !== undefined) {
      sourceUrl = body.url.trim();
      let parsed: URL;
      try {
        parsed = new URL(sourceUrl);
      } catch {
        return errorResponse(422, "validation_failed", "Enter a valid URL.", [
          { field: "url", issue: "Not a URL." },
        ]);
      }
      if (parsed.hostname.includes("unreachable")) {
        return errorResponse(
          502,
          "dependency_unavailable",
          "The Agent Card could not be fetched (connection timed out).",
        );
      }
      const slug =
        parsed.pathname
          .split("/")
          .filter(Boolean)
          .find((s) => !s.startsWith(".")) ??
        parsed.hostname.split(".")[0] ??
        "agent";
      const name = slug.replace(/[-_]+/g, " ").replace(/\b\w/g, (c) => c.toUpperCase());
      card = {
        name,
        description: `${name} published by ${parsed.hostname}.`,
        url: `${parsed.protocol}//${parsed.host}/a2a`,
        version: "1.0.0",
        protocolVersion: "0.3.0",
        provider: {
          organization: parsed.hostname.split(".").slice(-2, -1)[0] ?? parsed.hostname,
          url: `${parsed.protocol}//${parsed.host}`,
        },
        capabilities: { streaming: true, pushNotifications: false },
        securitySchemes: { bearer: { type: "http", scheme: "bearer" } },
        skills: [
          {
            id: "answer",
            name: "Answer questions",
            description: `Answers questions about ${name.toLowerCase()}.`,
            tags: ["qa"],
          },
          {
            id: "summarize",
            name: "Summarize",
            description: "Summarises documents shared in the conversation.",
            tags: ["summarization"],
          },
        ],
      };
    } else if (body.card && typeof body.card === "object") {
      card = body.card as Record<string, unknown>;
    } else {
      return errorResponse(400, "bad_request", "Provide a card URL or the card JSON.");
    }
    const missing = ["name", "url", "skills"].filter((f) => !(f in card));
    if (missing.length) {
      return errorResponse(
        422,
        "validation_failed",
        "The Agent Card is missing required fields.",
        missing.map((field) => ({ field, issue: "Required by the A2A Agent Card schema." })),
      );
    }
    const endpoint = String(card.url);
    const warnings: string[] = [
      "The card is not signed. Confirm the publisher before registering.",
    ];
    if (endpoint.startsWith("http://"))
      warnings.unshift(
        "The endpoint uses plain HTTP. Agent OS will refuse to call it until it uses HTTPS.",
      );
    if (ctx.data.agents.some((a) => a.name.toLowerCase() === String(card.name).toLowerCase())) {
      warnings.unshift(`An agent named "${String(card.name)}" is already registered.`);
    }
    const provider = card.provider as { organization?: string; url?: string } | undefined;
    const caps = (card.capabilities ?? {}) as { streaming?: boolean; pushNotifications?: boolean };
    const preview: AgentCardPreview = {
      name: String(card.name),
      description: String(card.description ?? ""),
      url: endpoint,
      version: String(card.version ?? "1.0.0"),
      provider: provider?.organization
        ? { organization: provider.organization, url: provider.url ?? null }
        : null,
      protocol_version: String(card.protocolVersion ?? "unknown"),
      skills: (
        (card.skills as { id?: string; name?: string; description?: string; tags?: string[] }[]) ??
        []
      ).map((s, i) => ({
        id: s.id ?? `skill-${i}`,
        name: s.name ?? `Skill ${i + 1}`,
        description: s.description ?? "",
        tags: s.tags ?? [],
      })),
      capabilities: {
        streaming: Boolean(caps.streaming),
        push_notifications: Boolean(caps.pushNotifications),
      },
      auth_schemes: Object.keys((card.securitySchemes as object | undefined) ?? {}),
      warnings,
    };
    void sourceUrl;
    return HttpResponse.json(preview);
  }),
  http.get(`${API}/agents/:id`, async ({ params }) => {
    const ctx = await guard("registry.agents.read");
    if (ctx instanceof Response) return ctx;
    const agent = ctx.data.agents.find((a) => a.id === params.id);
    if (!agent) return errorResponse(404, "not_found", "No agent with that id in this tenant.");
    return HttpResponse.json(agent);
  }),
  http.post(`${API}/agents`, async ({ request }) => {
    const ctx = await guard("registry.agents.register");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as RegisterAgentRequest;
    const issues: { field: string; issue: string }[] = [];
    if (!body.name?.trim()) issues.push({ field: "name", issue: "Enter a name." });
    if (!body.team?.trim()) issues.push({ field: "team", issue: "Choose the owning team." });
    if (!/^https:\/\//.test(body.endpoint_url ?? ""))
      issues.push({ field: "endpoint_url", issue: "Use an https:// URL." });
    if (issues.length)
      return errorResponse(422, "validation_failed", "Some fields need attention.", issues);
    if (ctx.data.agents.some((a) => a.name.toLowerCase() === body.name.trim().toLowerCase())) {
      return errorResponse(
        409,
        "conflict",
        `An agent named "${body.name.trim()}" already exists.`,
        [{ field: "name", issue: "Already in use in this tenant." }],
      );
    }
    const me = ctx.data.members.find((m) => m.user_id === ctx.userId);
    const now = new Date().toISOString();
    const agent: AgentDetail = {
      id: `agt_${body.name
        .trim()
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")}`,
      name: body.name.trim(),
      description: body.description.trim(),
      source: "external",
      protocol: body.protocol,
      status: "in_review",
      owner: { id: ctx.userId, name: me?.name ?? "You", team: body.team },
      latest_version: body.version || "1.0.0",
      provider: null,
      channels: [],
      tags: body.tags,
      usage_30d: null,
      updated_at: now,
      created_at: now,
      endpoint_url: body.endpoint_url,
      card_url: body.card_url ?? null,
      skills: [],
      tools: [],
      versions: [
        {
          version: body.version || "1.0.0",
          digest: `sha256:${Math.random().toString(16).slice(2, 14)}`,
          status: "published",
          published_at: now,
          published_by: me?.name ?? "You",
          notes: "Registered.",
        },
      ],
      approvals: [],
      draft_id: null,
    };
    ctx.data.agents.unshift(agent);
    return HttpResponse.json(agent, { status: 201 });
  }),
];
