/** AGENTOS_MOCK_LAYER — ingestion (contracts/http/ingestion/v1/openapi.yaml). */
import { http, HttpResponse } from "msw";
import type {
  DiscoveredTool,
  ImportRun,
  IngestedSession,
  Root,
  SessionProject,
  SessionTokens,
  Source,
  SourceCreate,
  SourceUpdate,
  ToolKind,
} from "@/features/ingestion/api";
import type { TenantData } from "../data/seed";
import { errorResponse, guard, paginate, API } from "../http";

const iso = (ms: number) => new Date(ms).toISOString();

function roots(data: TenantData): Root[] {
  const codex = data.sources.find((s) => s.root === "codex");
  return [
    { name: "claude-code", kind: "claude_code", available: true },
    { name: "codex", kind: "codex", available: codex?.status.error?.code !== "root_unavailable" },
  ];
}

const TOOL_KINDS: ToolKind[] = ["claude_code", "codex", "copilot"];
const CATEGORIES = ["input_uncached", "cache_read", "cache_write", "output", "reasoning"] as const;

/** Per-tool activity as GET /ingestion/tools reports it. */
function tools(data: TenantData): DiscoveredTool[] {
  const items: DiscoveredTool[] = [];
  for (const kind of TOOL_KINDS) {
    const sessions = data.sessions.filter((s) => s.kind === kind);
    const sources = data.sources.filter((s) => s.kind === kind);
    if (!sessions.length && !sources.length) continue;
    const agents = new Set(sources.map((s) => s.agent_id));
    const [only] = agents;
    const tokens = {} as SessionTokens;
    for (const name of CATEGORIES) {
      const counts = sessions.map((s) => s.tokens[name]).filter((v): v is number => v !== null);
      tokens[name] = counts.length ? counts.reduce((a, b) => a + b, 0) : null;
    }
    const starts = sessions.map((s) => s.started_at).filter((v): v is string => v !== null);
    const ends = sessions
      .map((s) => s.ended_at ?? s.started_at)
      .filter((v): v is string => v !== null);
    items.push({
      kind,
      agent_id: agents.size === 1 ? (only ?? null) : null,
      sources: sources.map((s) => ({
        id: s.id,
        agent_id: s.agent_id,
        simulated: s.root?.startsWith("fixtures-") ?? false,
      })),
      session_count: sessions.length,
      mapped_session_count: sessions.filter((s) => s.mapping !== "unmapped").length,
      project_count: new Set(sessions.map((s) => s.project_key)).size,
      first_active_at: starts.sort()[0] ?? null,
      last_active_at: ends.sort().at(-1) ?? null,
      models: [...new Set(sessions.flatMap((s) => s.models))].sort(),
      tokens,
    });
  }
  return items.sort((a, b) => b.session_count - a.session_count || a.kind.localeCompare(b.kind));
}

/** Source mapping changed: its sessions without a project mapping, and their usage, follow it. */
function attributeSource(data: TenantData, source: Source) {
  const moved = new Set<string>();
  for (const session of data.sessions) {
    if (!session.source_ids.includes(source.id) || session.mapping === "project") continue;
    session.agent_id = source.agent_id;
    session.mapping = source.agent_id ? "source" : "unmapped";
    session.revision += 1;
    moved.add(session.session_id);
  }
  for (const u of data.usage)
    if (u.session_id && moved.has(u.session_id))
      u.agent = source.agent_id ? { id: source.agent_id, name: "" } : null;
}

/** Moves queued and running imports forward one step per poll, like the worker would. */
function advance(data: TenantData) {
  const now = Date.now();
  for (const source of data.sources) {
    const run = source.status.last_run;
    if (!run || (run.status !== "queued" && run.status !== "running")) continue;
    if (run.status === "queued") {
      run.status = "running";
      run.started_at = iso(now);
      run.files = { seen: 120, read: 0, skipped: 0, rotated: 0 };
      source.status.state = "running";
      continue;
    }
    run.files.read = Math.min(run.files.seen, run.files.read + 40);
    if (run.files.read < run.files.seen) continue;
    run.status = "succeeded";
    run.finished_at = iso(now);
    run.counts = { accepted: 184, duplicate: 12, failed: 0, skipped: 2 };
    run.usage_recorded = 4;
    const totals = source.status.totals;
    source.status = {
      ...source.status,
      state: "ok",
      error: null,
      last_sync_at: iso(now),
      last_attempt_at: run.requested_at,
      next_poll_at: source.poll_interval_seconds
        ? iso(now + source.poll_interval_seconds * 1000)
        : null,
      pending_bytes: 0,
      totals: {
        accepted: totals.accepted + run.counts.accepted,
        duplicate: totals.duplicate + run.counts.duplicate,
        failed: totals.failed,
        skipped: totals.skipped + run.counts.skipped,
      },
    };
  }
}

function findSource(data: TenantData, id: unknown): Source | undefined {
  return data.sources.find((s) => s.id === id);
}

export const ingestionHandlers = [
  http.get(`${API}/ingestion/connections`, async () => {
    const ctx = await guard("ingestion.sources.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json({ items: [], next_cursor: null });
  }),
  http.get(`${API}/ingestion/connection-providers`, async () => {
    const ctx = await guard("ingestion.connections.manage");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json({
      items: [
        { kind: "github_copilot", sign_in: "needs_setup" },
        { kind: "openai", sign_in: "unsupported" },
        { kind: "anthropic", sign_in: "unsupported" },
        { kind: "copilot_studio", sign_in: "needs_setup" },
      ],
    });
  }),
  http.get(`${API}/ingestion/roots`, async () => {
    const ctx = await guard("ingestion.sources.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json({ items: roots(ctx.data) });
  }),
  http.get(`${API}/ingestion/sources`, async ({ request }) => {
    const ctx = await guard("ingestion.sources.read");
    if (ctx instanceof Response) return ctx;
    advance(ctx.data);
    return HttpResponse.json(paginate(ctx.data.sources, new URL(request.url), 50));
  }),
  http.post(`${API}/ingestion/sources`, async ({ request }) => {
    const ctx = await guard("ingestion.sources.manage");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as SourceCreate;
    const details: { field: string; issue: string }[] = [];
    if (!body.name?.trim()) details.push({ field: "name", issue: "Enter a name." });
    const root = roots(ctx.data).find((r) => r.name === body.root);
    if (body.kind !== "normalized_batch" && (!root || root.kind !== body.kind))
      details.push({ field: "root", issue: "Choose a mounted folder of the same kind." });
    if (details.length)
      return errorResponse(422, "validation_failed", "Check the source.", details);
    const now = iso(Date.now());
    const source: Source = {
      id: crypto.randomUUID(),
      kind: body.kind,
      name: body.name.trim(),
      enabled: body.enabled,
      root: body.root ?? null,
      agent_id: null,
      poll_interval_seconds: body.poll_interval_seconds ?? null,
      created_at: now,
      updated_at: now,
      status: {
        state: body.enabled ? "never_synced" : "disabled",
        error: null,
        files_tracked: 0,
        last_attempt_at: null,
        last_run: null,
        last_sync_at: null,
        next_poll_at: null,
        pending_bytes: 0,
        quarantined: 0,
        totals: { accepted: 0, duplicate: 0, failed: 0, skipped: 0 },
      },
    };
    ctx.data.sources.push(source);
    return HttpResponse.json(source, { status: 201 });
  }),
  http.get(`${API}/ingestion/sources/:id`, async ({ params }) => {
    const ctx = await guard("ingestion.sources.read");
    if (ctx instanceof Response) return ctx;
    advance(ctx.data);
    const source = findSource(ctx.data, params.id);
    return source
      ? HttpResponse.json(source)
      : errorResponse(404, "not_found", "Source not found.");
  }),
  http.patch(`${API}/ingestion/sources/:id`, async ({ params, request }) => {
    const ctx = await guard("ingestion.sources.manage");
    if (ctx instanceof Response) return ctx;
    const source = findSource(ctx.data, params.id);
    if (!source) return errorResponse(404, "not_found", "Source not found.");
    const body = (await request.json()) as SourceUpdate;
    if (body.name !== undefined && !body.name.trim())
      return errorResponse(422, "validation_failed", "Check the source.", [
        { field: "name", issue: "Enter a name." },
      ]);
    if (body.name !== undefined) source.name = body.name.trim();
    if (body.poll_interval_seconds !== undefined)
      source.poll_interval_seconds = body.poll_interval_seconds;
    if (body.agent_id !== undefined && body.agent_id !== source.agent_id) {
      source.agent_id = body.agent_id;
      attributeSource(ctx.data, source);
    }
    if (body.enabled !== undefined && body.enabled !== source.enabled) {
      source.enabled = body.enabled;
      source.status.state = body.enabled
        ? source.status.last_sync_at
          ? "ok"
          : "never_synced"
        : "disabled";
      source.status.next_poll_at = null;
    }
    source.updated_at = iso(Date.now());
    return HttpResponse.json(source);
  }),
  http.post(`${API}/ingestion/sources/:id/imports`, async ({ params, request }) => {
    const ctx = await guard("ingestion.imports.run");
    if (ctx instanceof Response) return ctx;
    const source = findSource(ctx.data, params.id);
    if (!source) return errorResponse(404, "not_found", "Source not found.");
    const { mode = "incremental" } = (await request.json().catch(() => ({}))) as {
      mode?: string;
    };
    if (!["incremental", "rescan", "retry"].includes(mode))
      return errorResponse(422, "validation_failed", "Check the import.", [
        { field: "mode", issue: "Use incremental, rescan or retry." },
      ]);
    if (!source.enabled)
      return errorResponse(409, "conflict", "This source is disabled. Enable it first.");
    if (source.status.state === "queued" || source.status.state === "running")
      return errorResponse(409, "conflict", "An import is already queued or running.");
    const run: ImportRun = {
      id: crypto.randomUUID(),
      source_id: source.id,
      mode: mode as ImportRun["mode"],
      status: "queued",
      requested_at: iso(Date.now()),
      started_at: null,
      finished_at: null,
      counts: { accepted: 0, duplicate: 0, failed: 0, skipped: 0 },
      files: { seen: 0, read: 0, skipped: 0, rotated: 0 },
      usage_recorded: 0,
      error: null,
    };
    ctx.data.imports.unshift(run);
    source.status.last_run = run;
    source.status.state = "queued";
    return HttpResponse.json(run, { status: 202 });
  }),
  http.get(`${API}/ingestion/imports/:id`, async ({ params }) => {
    const ctx = await guard("ingestion.sources.read");
    if (ctx instanceof Response) return ctx;
    advance(ctx.data);
    const run = ctx.data.imports.find((r) => r.id === params.id);
    return run ? HttpResponse.json(run) : errorResponse(404, "not_found", "Import not found.");
  }),
  http.get(`${API}/ingestion/sources/:id/quarantine`, async ({ params, request }) => {
    const ctx = await guard("ingestion.sources.read");
    if (ctx instanceof Response) return ctx;
    if (!findSource(ctx.data, params.id))
      return errorResponse(404, "not_found", "Source not found.");
    const items = ctx.data.quarantine.filter((q) => q.source_id === params.id);
    return HttpResponse.json(paginate(items, new URL(request.url), 20));
  }),
  http.get(`${API}/ingestion/sessions`, async ({ request }) => {
    const ctx = await guard("ingestion.sessions.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const kind = url.searchParams.get("kind");
    const mapped = url.searchParams.get("mapped");
    const project = url.searchParams.get("project_key");
    const mine = url.searchParams.get("imported_by") === "me";
    const items = ctx.data.sessions.filter(
      (s) =>
        (!kind || s.kind === kind) &&
        (!mine || s.imported_by === ctx.userId) &&
        (!project || s.project_key === (project === "none" ? null : project)) &&
        (mapped === null || (s.mapping !== "unmapped") === (mapped === "true")),
    );
    return HttpResponse.json(paginate(items, url, 10));
  }),
  http.get(`${API}/ingestion/sessions/by-project`, async ({ request }) => {
    const ctx = await guard("ingestion.sessions.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const kind = url.searchParams.get("kind");
    const mapped = url.searchParams.get("mapped");
    const mine = url.searchParams.get("imported_by") === "me";
    const byProject = new Map<string | null, IngestedSession[]>();
    for (const session of ctx.data.sessions) {
      if (kind && session.kind !== kind) continue;
      if (mine && session.imported_by !== ctx.userId) continue;
      if (mapped !== null && (session.mapping !== "unmapped") !== (mapped === "true")) continue;
      const items = byProject.get(session.project_key) ?? [];
      items.push(session);
      byProject.set(session.project_key, items);
    }
    const groups: SessionProject[] = [...byProject].map(([key, items]) => {
      const project = ctx.data.projects.find((p) => p.project_key === key);
      const tokens: SessionTokens = {
        input_uncached: null,
        cache_read: null,
        cache_write: null,
        output: null,
        reasoning: null,
      };
      for (const session of items) {
        for (const category of CATEGORIES) {
          const count = session.tokens[category];
          if (count !== null) tokens[category] = (tokens[category] ?? 0) + count;
        }
      }
      const activity = items
        .map((s) => s.ended_at ?? s.started_at ?? "1970-01-01T00:00:00Z")
        .sort();
      const usage = items
        .filter((s) => s.usage_record_count > 0)
        .map((s) => s.started_at ?? activity[0]!)
        .sort();
      return {
        project_key: key,
        label: project?.alias ?? project?.label ?? items[0]!.project_label,
        repository: project?.repository ?? null,
        branch: project?.branch ?? null,
        session_count: items.length,
        last_activity_at: activity.at(-1)!,
        first_usage_at: usage[0] ?? null,
        last_usage_at: usage.at(-1) ?? null,
        tokens,
        members: TOOL_KINDS.flatMap((kind) => {
          const ids = items
            .filter((s) => s.kind === kind)
            .map((s) => s.session_id)
            .sort();
          return ids.length ? [{ kind, session_ids: ids }] : [];
        }),
      };
    });
    groups.sort(
      (a, b) =>
        b.last_activity_at.localeCompare(a.last_activity_at) ||
        (b.project_key ?? "").localeCompare(a.project_key ?? ""),
    );
    return HttpResponse.json(paginate(groups, url, 10));
  }),
  http.get(`${API}/ingestion/sessions/:id`, async ({ params }) => {
    const ctx = await guard("ingestion.sessions.read");
    if (ctx instanceof Response) return ctx;
    const session = ctx.data.sessions.find((s) => s.id === params.id);
    if (!session) return errorResponse(404, "not_found", "Session not found.");
    return HttpResponse.json(session);
  }),
  http.get(`${API}/ingestion/tools`, async () => {
    const ctx = await guard("ingestion.sessions.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json({ items: tools(ctx.data) });
  }),
  http.get(`${API}/ingestion/projects`, async ({ request }) => {
    const ctx = await guard("ingestion.sessions.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json(paginate(ctx.data.projects, new URL(request.url), 10));
  }),
  http.get(`${API}/ingestion/projects/:key`, async ({ params }) => {
    const ctx = await guard("ingestion.sessions.read");
    if (ctx instanceof Response) return ctx;
    const project = ctx.data.projects.find((p) => p.project_key === params.key);
    if (!project) return errorResponse(404, "not_found", "Project not found.");
    const projectSessions = ctx.data.sessions.filter((s) => s.project_key === project.project_key);
    const sumToken = (
      field: "input_uncached" | "cache_read" | "cache_write" | "output" | "reasoning",
    ) => {
      const vals = projectSessions
        .map((s) => s.tokens[field])
        .filter((v): v is number => v !== null);
      return vals.length ? vals.reduce((a, b) => a + b, 0) : null;
    };
    const starts = projectSessions
      .map((s) => s.started_at)
      .filter((v): v is string => v !== null)
      .sort();
    const ends = projectSessions
      .map((s) => s.ended_at ?? s.started_at)
      .filter((v): v is string => v !== null)
      .sort();
    return HttpResponse.json({
      ...project,
      session_count: projectSessions.length,
      message_count: projectSessions.reduce((a, s) => a + s.message_count, 0),
      tool_call_count: projectSessions.reduce((a, s) => a + s.tool_call_count, 0),
      usage_record_count: projectSessions.reduce((a, s) => a + s.usage_record_count, 0),
      tool_names: [...new Set(projectSessions.flatMap((s) => s.tool_names))].sort(),
      models: [...new Set(projectSessions.flatMap((s) => s.models))].sort(),
      tokens: {
        input_uncached: sumToken("input_uncached"),
        cache_read: sumToken("cache_read"),
        cache_write: sumToken("cache_write"),
        output: sumToken("output"),
        reasoning: sumToken("reasoning"),
      },
      first_seen_at: starts[0] ?? null,
      last_seen_at: ends.at(-1) ?? null,
      session_ids: projectSessions.map((s) => s.session_id),
    });
  }),
  http.put(`${API}/ingestion/projects/:key/mapping`, async ({ params, request }) => {
    const ctx = await guard("ingestion.mappings.manage");
    if (ctx instanceof Response) return ctx;
    const project = ctx.data.projects.find((p) => p.project_key === params.key);
    if (!project) return errorResponse(404, "not_found", "Project not found.");
    const body = (await request.json()) as {
      agent_id?: string | null;
      alias?: string | null;
    };
    if ("agent_id" in body) {
      const agentId = body.agent_id ?? null;
      if (agentId && !ctx.data.agents.some((a) => a.id === agentId))
        return errorResponse(422, "validation_failed", "Check the mapping.", [
          { field: "agent_id", issue: "Choose an agent in this tenant." },
        ]);
      project.agent_id = agentId;
      for (const session of ctx.data.sessions) {
        if (session.project_key !== project.project_key) continue;
        const source = ctx.data.sources.find((s) => session.source_ids.includes(s.id));
        session.agent_id = agentId ?? source?.agent_id ?? null;
        session.mapping = agentId ? "project" : session.agent_id ? "source" : "unmapped";
        session.revision += 1;
        for (const u of ctx.data.usage)
          if (u.session_id === session.session_id)
            u.agent = session.agent_id ? { id: session.agent_id, name: "" } : null;
      }
    }
    if ("alias" in body) {
      project.alias = body.alias ?? null;
      for (const session of ctx.data.sessions) {
        if (session.project_key !== project.project_key) continue;
        session.project_label = project.alias ?? project.label;
      }
    }
    return HttpResponse.json(project);
  }),
];
