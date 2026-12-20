/**
 * AGENTOS_MOCK_LAYER — contract-shaped state behind the registry, studio, runtime, marketplace and
 * distribution mocks. Built once per tenant from the sample seed, so every value still traces back to
 * it; handlers then change it the way the services change their own databases.
 */
import { DEV_TENANTS } from "@/features/identity/devAccounts";
import type { distribution, marketplace, registry, runtime, studio } from "@/lib/api/generated";
import { CHANNEL_TYPES } from "./channelTypes";
import { versionNumber } from "./governance";
import type { AgentDetail, Draft as SeedDraft, RunDetail } from "./legacy";
import { hash } from "./rng";
import type { TenantData } from "./seed";

type R = registry.components["schemas"];
type S = studio.components["schemas"];
type RT = runtime.components["schemas"];
type M = marketplace.components["schemas"];
type D = distribution.components["schemas"];

export type Agent = R["Agent"];
export type AgentVersion = R["VersionSummary"];
export type CardImport = R["AgentCardImport"];
export type Draft = S["Draft"];
export type Publication = S["Publication"];
export type Run = RT["Run"];
export type Listing = M["Listing"];
export type Channel = D["ChannelDetailOut"];
export type Credential = D["CredentialOut"];

export interface ContractState {
  tenantId: string;
  agents: Agent[];
  agentGrants: Map<string, Map<string, R["GrantPermission"]>>;
  /** Newest first, per agent id. */
  versions: Map<string, AgentVersion[]>;
  imports: CardImport[];
  drafts: Draft[];
  publications: Publication[];
  runs: Run[];
  listings: Listing[];
  community: Map<string, { likes: Set<string>; adopters: Set<string>; comments: M["Comment"][] }>;
  channels: Channel[];
  credentials: Credential[];
}

const states = new WeakMap<TenantData, ContractState>();

export function contractState(data: TenantData): ContractState {
  let state = states.get(data);
  if (!state) {
    state = build(data);
    states.set(data, state);
  }
  return state;
}

/** Deterministic hex derived from a seed value, for ids and digests. */
export function hex(seed: string, length = 64): string {
  let out = "";
  for (let i = 0; out.length < length; i += 1) {
    out += (hash(`${seed}:${i}`) >>> 0).toString(16).padStart(8, "0");
  }
  return out.slice(0, length);
}

export const digestOf = (seed: string) => `sha256:${hex(seed)}`;

export function providerOf(model: string): string {
  if (/claude/i.test(model)) return "anthropic";
  if (/gpt|^o\d/i.test(model)) return "openai";
  return "local";
}

const iso = (ms: number) => new Date(ms).toISOString();

function parseObject(text: string): Record<string, unknown> | null {
  try {
    const value: unknown = JSON.parse(text);
    return value && typeof value === "object" && !Array.isArray(value)
      ? (value as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

const LIFECYCLE: Record<AgentDetail["status"], Agent["lifecycle"]> = {
  draft: "draft",
  in_review: "active",
  eval_failed: "active",
  approved: "active",
  withdrawn: "deprecated",
};

function agentOf(a: AgentDetail, tenantId: string): Agent {
  return {
    id: a.id,
    tenant_id: tenantId,
    name: a.name,
    description: a.description,
    kind: a.source,
    protocol: a.source === "native" ? null : a.protocol === "openapi" ? "rest" : a.protocol,
    lifecycle: LIFECYCLE[a.status],
    visibility: "tenant",
    owner_id: a.owner.id,
    team: a.owner.team,
    provider: a.source === "native" ? null : a.provider,
    endpoint_url: a.endpoint_url,
    tags: a.tags,
    capabilities: a.skills.map((s) => s.id),
    latest_version: a.latest_version ? versionNumber(a, a.latest_version) : null,
    execution: {
      mode: a.source === "native" ? "hosted" : "external",
      endpoint_verified: false,
    },
    provenance: {
      source: a.source === "native" ? "studio" : a.card_url ? "a2a_card" : "manual",
      registered_by: a.owner.id,
      untrusted_fields: a.card_url ? ["description", "capabilities", "endpoint_url"] : [],
    },
    revision: 1,
    created_at: a.created_at,
    updated_at: a.updated_at,
  };
}

function versionsOf(a: AgentDetail, draft: SeedDraft | undefined): AgentVersion[] {
  const model = draft?.definition.model;
  return a.versions
    .map((v) => ({
      agent_id: a.id,
      version: versionNumber(a, v.version),
      digest: digestOf(`${a.id}:${v.version}`),
      status: v.status === "withdrawn" ? ("withdrawn" as const) : ("published" as const),
      published_at: v.published_at,
      published_by: a.owner.id,
      source:
        a.source === "native"
          ? ("studio" as const)
          : a.card_url
            ? ("a2a_card" as const)
            : ("manual" as const),
      model: model ? { provider: providerOf(model), name: model } : null,
      tools: a.source === "native" && a.tools.length ? ["catalog.search"] : [],
      capabilities: a.skills.map((s) => s.id),
      withdrawn_at: v.status === "withdrawn" ? v.published_at : null,
    }))
    .sort((x, y) => y.version - x.version);
}

/** Validation the studio service runs before saving or publishing. */
export function validateDraft(d: Pick<Draft, "name" | "instructions" | "model" | "tools">) {
  const problems: { field: string; issue: string }[] = [];
  if (!d.name.trim()) problems.push({ field: "name", issue: "Enter a name." });
  if (!d.instructions.trim())
    problems.push({ field: "instructions", issue: "Write the agent's instructions." });
  if (!d.model) problems.push({ field: "model", issue: "Choose a model." });
  for (const tool of d.tools)
    if (tool !== "catalog.search")
      problems.push({ field: "tools", issue: `${tool} is not an available tool.` });
  return { valid: problems.length === 0, problems };
}

function draftOf(d: SeedDraft, agent: AgentDetail | undefined): Draft {
  const latest = d.base_version && agent ? versionNumber(agent, d.base_version) : null;
  const draft: Draft = {
    id: d.id,
    agent_id: latest ? d.agent_id : null,
    name: d.name,
    description: d.definition.description,
    instructions: d.definition.instructions,
    model: { provider: providerOf(d.definition.model), model: d.definition.model },
    tools: d.definition.tools.some((t) => t.enabled) ? ["catalog.search"] : [],
    input_schema: parseObject(d.definition.input_schema),
    test_inputs: d.saved_cases.map((c) => parseObject(c.input) ?? { message: c.input }),
    latest_version: latest,
    revision: d.revision,
    validation: { valid: true, problems: [] },
    visibility: "tenant",
    created_at: agent?.created_at ?? d.updated_at,
    created_by: d.owner.id,
    updated_at: d.updated_at,
    updated_by: d.owner.id,
  };
  draft.validation = validateDraft(draft);
  return draft;
}

function publicationsOf(d: Draft, versions: AgentVersion[]): Publication[] {
  if (!d.agent_id || d.latest_version === null) return [];
  const latest = d.latest_version;
  return versions.map((v) => ({
    agent_id: v.agent_id,
    digest: v.digest,
    draft_id: d.id,
    draft_revision: Math.max(1, d.revision - (latest - v.version)),
    kind: "publish",
    published_at: v.published_at,
    published_by: v.published_by,
    reverted_from: null,
    version: v.version,
  }));
}

const MODE_OF: Record<string, Run["mode"]> = {
  Playground: "playground",
  API: "api",
  MCP: "mcp",
  Copilot: "mcp",
  ChatGPT: "mcp",
  Claude: "mcp",
};

const RUN_ERRORS: RT["RunError"]["code"][] = [
  "provider_rejected",
  "provider_unavailable",
  "provider_rate_limited",
  "provider_outcome_unknown",
  "model_not_configured",
  "tool_failed",
  "tool_not_permitted",
  "limit_exceeded",
  "timed_out",
  "cancelled",
  "license_revoked",
  "internal_error",
];

function runOf(r: RunDetail, agent: AgentDetail | undefined): Run {
  const start = Date.parse(r.started_at);
  const label = r.version ?? agent?.latest_version ?? null;
  const simulated = r.mode === "deterministic";
  const provider = simulated ? "local" : providerOf(r.model);
  const model = simulated ? "deterministic" : r.model;
  const code = r.error?.code as RT["RunError"]["code"] | undefined;
  return {
    id: r.id,
    agent_id: r.agent_id,
    agent_version: label && agent ? versionNumber(agent, label) : 1,
    mode: MODE_OF[r.channel] ?? "api",
    status: r.status,
    created_at: r.started_at,
    created_by: agent?.owner.id ?? "",
    started_at: r.started_at,
    finished_at: r.duration_ms === null ? null : iso(start + r.duration_ms),
    latency_ms: r.duration_ms,
    error_code: r.error?.code ?? null,
    execution: {
      provider,
      model,
      digest: r.digest ?? digestOf(`${r.agent_id}:${label ?? "draft"}`),
      simulated,
      rate_version: null,
    },
    input: { message: "Sample input" },
    output: r.output === null ? null : { text: r.output },
    error: r.error
      ? {
          code: code && RUN_ERRORS.includes(code) ? code : "internal_error",
          message: r.error.message,
          retryable: false,
        }
      : null,
    steps: r.steps.map((s, i) => ({
      seq: i + 1,
      kind: s.kind,
      status: s.status === "ok" ? "completed" : "failed",
      started_at: iso(start + s.offset_ms),
      finished_at: iso(start + s.offset_ms + s.duration_ms),
      latency_ms: s.duration_ms,
      ...(s.kind === "model" ? { provider, model } : { tool_id: s.name }),
    })),
    tool_call_count: r.tool_calls,
    usage: {
      currency: "USD",
      estimated_cost: r.cost,
      pricing_status: r.cost === null ? "unpriced" : "priced",
      tokens: {
        input_uncached: r.input_tokens,
        output: r.output_tokens,
        cache_read: 0,
        cache_write: 0,
      },
      usage_ids: [],
    },
    cancel_requested: false,
    deadline_at: iso(start + 120_000),
  };
}

const CATEGORY: Record<string, M["Category"]> = {
  Finance: "finance",
  Sales: "sales",
  Support: "support",
  Legal: "legal",
  IT: "engineering",
  Engineering: "engineering",
  People: "operations",
  Operations: "operations",
  Data: "data",
};

export function categoryFor(team: string | null): M["Category"] {
  return (team && CATEGORY[team]) || "other";
}

export function agentSummaryOf(a: Agent): M["AgentSummary"] {
  if (a.kind === "assistant") throw new Error("AI assistants do not have Marketplace summaries.");
  return {
    id: a.id,
    name: a.name,
    description: a.description,
    kind: a.kind,
    lifecycle: a.lifecycle,
    owner_id: a.owner_id,
    team: a.team,
    tags: a.tags,
    capabilities: a.capabilities,
    protocol: a.protocol,
    provider: a.provider,
    untrusted_fields: a.provenance.untrusted_fields,
  };
}

export function offeredVersionOf(v: AgentVersion): M["Version"] {
  return {
    version: v.version,
    digest: v.digest,
    status: v.status,
    published_at: v.published_at,
    source: v.source,
    model: v.model ? { ...v.model } : null,
    tools: v.tools ?? [],
    capabilities: v.capabilities ?? [],
  };
}

export function listingOf(
  a: Agent,
  v: AgentVersion,
  category: M["Category"],
  by: string,
  at: string,
  pinned: number | null = null,
): Listing {
  return {
    id: `lst_${hex(`${a.id}:listing`, 12)}`,
    tenant_id: a.tenant_id,
    agent_id: a.id,
    agent: agentSummaryOf(a),
    available: v.status === "published" && a.lifecycle === "active",
    category,
    offered_version: offeredVersionOf(v),
    pinned_version: pinned,
    version: pinned,
    published_at: at,
    published_by: by,
    status: "published",
    withdrawal_reason: null,
    withdrawn_at: null,
  };
}

const SETUP: Record<Channel["type"], Channel["setup_status"]> = {
  mcp: "locally_verified",
  claude: "externally_verified",
  copilot: "published",
  chatgpt: "configured",
};

const ORDER: Channel["setup_status"][] = [
  "configured",
  "locally_verified",
  "externally_verified",
  "published",
];

export function profileOf(type: Channel["type"]) {
  return CHANNEL_TYPES.find((t) => t.type === type)!;
}

function evidenceFor(channelId: string, status: Channel["setup_status"], at: string, by: string) {
  const reached = ORDER.indexOf(status);
  const kinds: [D["EvidenceKind"], number][] = [
    ["local_connection_test", 1],
    ["external_connection_test", 2],
    ["publication_record", 3],
  ];
  return kinds
    .filter(([, level]) => reached >= level)
    .map(([kind, level]) => ({
      id: `evd_${hex(`${channelId}:${kind}`, 12)}`,
      kind,
      passed: true,
      reason: null,
      recorded_at: at,
      recorded_by: by,
      status_before: ORDER[level - 1]!,
      status_after: ORDER[level]!,
      details:
        kind === "publication_record"
          ? { reference_url: "https://admin.microsoft.com/" }
          : { target: kind === "local_connection_test" ? "local" : "external" },
    }))
    .reverse();
}

function build(data: TenantData): ContractState {
  const tenantId = DEV_TENANTS.find((t) => t.slug === data.slug)!.id;
  const seedDrafts = new Map(data.drafts.map((d) => [d.agent_id, d]));
  const registered = data.agents.filter((a) => a.source !== "native" || a.latest_version);
  const agents = registered.map((a) => agentOf(a, tenantId));
  const versions = new Map(registered.map((a) => [a.id, versionsOf(a, seedDrafts.get(a.id))]));
  const seedAgent = (id: string) => data.agents.find((a) => a.id === id);
  const drafts = data.drafts.map((d) => draftOf(d, seedAgent(d.agent_id)));
  const publications = drafts.flatMap((d) =>
    publicationsOf(d, versions.get(d.agent_id ?? "") ?? []),
  );
  const runs = data.runs.map((r) => runOf(r, seedAgent(r.agent_id)));

  const launchable = agents.filter((a) => a.lifecycle === "active" && a.latest_version !== null);
  const listings = launchable
    .filter((agent, i) => i % 3 !== 2 && agent.id !== "agt_translation-reviewer")
    .map((a) =>
      listingOf(a, versions.get(a.id)![0]!, categoryFor(a.team), a.owner_id, a.updated_at),
    );
  const members = [...new Set(agents.map((agent) => agent.owner_id))];
  const community: ContractState["community"] = new Map(
    listings.map((listing, index) => [
      listing.id,
      {
        likes: new Set(
          members.filter((member) => member !== listing.published_by).slice(0, (index % 4) + 1),
        ),
        adopters: new Set(members.slice(0, (index % 5) + 1)),
        comments:
          index % 2
            ? []
            : [
                {
                  id: `cmt_${hex(listing.id)}`,
                  author_id: listing.published_by,
                  body: "Try this on a sample first, and let me know how it fits your team's workflow.",
                  created_at: listing.published_at,
                },
              ],
      },
    ]),
  );

  const channels: Channel[] = [];
  for (const a of launchable) {
    const seed = seedAgent(a.id)!;
    for (const ref of seed.channels) {
      const type = CHANNEL_TYPES.find((t) => t.type === ref.kind)?.type;
      if (!type || channels.length >= 10) continue;
      const id = `chn_${hex(`${a.id}:${type}`, 12)}`;
      const profile = profileOf(type);
      channels.push({
        id,
        type,
        agent_id: a.id,
        agent_version: a.latest_version!,
        display_name: `${a.name} for ${profile.label}`,
        public_mcp_url: type === "chatgpt" ? null : "https://agents.northwind.example/mcp/v1",
        setup_status: SETUP[type],
        state: "active",
        state_reason: null,
        created_at: a.updated_at,
        updated_at: a.updated_at,
        profile,
        evidence: evidenceFor(id, SETUP[type], a.updated_at, a.owner_id),
      });
    }
  }

  return {
    tenantId,
    agents,
    agentGrants: new Map(),
    versions,
    imports: [],
    drafts,
    publications,
    runs,
    listings,
    community,
    channels,
    credentials: [],
  };
}
