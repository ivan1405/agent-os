/** AGENTOS_MOCK_LAYER — sample data for the typed mock API. Every number on screen derives from it. */
import { DEV_TENANTS, DEV_USERS } from "@/features/identity/devAccounts";
import type { Dataset, EvalCase, EvalRun } from "@/features/evaluations/api";
import type { Allocation, Budget, PriceVersion, UsageSource } from "@/features/finops/api";
import type { Approval, AuditEvent, Policy, Requirements } from "@/features/governance/api";
import type {
  ActionableError,
  Counts,
  ImportRun,
  IngestedSession,
  Project,
  QuarantineEntry,
  Source,
} from "@/features/ingestion/api";
import type {
  AgentDetail,
  AgentProtocol,
  AgentSource,
  AgentStatus,
  ChannelDetail,
  ChannelKind,
  ChannelRef,
  Draft,
  Listing,
  Member,
  PersonRef,
  RunDetail,
  RunStatus,
  ToolGrant,
} from "./legacy";
import type { PricingStatus } from "@/lib/api/types";
import { evidenceFor, policyFor, recordAudit, versionNumber } from "./governance";
import { hash, rng } from "./rng";

/** One aggregated usage record. FinOps cost lines and observability totals both derive from these. */
export interface MockUsageRecord {
  id: string;
  occurred_at: string;
  source: UsageSource;
  agent: { id: string; name: string } | null;
  agent_version: number | null;
  team: string | null;
  /** Imported records: the tool's session id (FinOps `session` dimension). */
  session_id?: string;
  /** Imported records: the user they were imported for (`imported_by=me`). */
  imported_by?: string;
  /** Native records: the user who started the runs. */
  initiated_by?: string;
  provider: string;
  model: string;
  events: number;
  uncached_input: number;
  cache_read: number;
  cache_write: number;
  output: number;
  cost: string | null;
  pricing_status: PricingStatus;
  rate_version: string | null;
  succeeded: number;
  latency_ms: number;
}

/** A budget as stored; the handler computes `current` from usage on every read. */
export type MockBudget = Omit<Budget, "current">;

export interface TenantData {
  slug: string;
  people: PersonRef[];
  channels: ChannelDetail[];
  agents: AgentDetail[];
  listings: Listing[];
  drafts: Draft[];
  runs: RunDetail[];
  usage: MockUsageRecord[];
  sources: Source[];
  imports: ImportRun[];
  quarantine: QuarantineEntry[];
  sessions: IngestedSession[];
  projects: Project[];
  budgets: MockBudget[];
  priceVersions: PriceVersion[];
  allocations: Allocation[];
  datasets: Dataset[];
  cases: EvalCase[];
  evalRuns: EvalRun[];
  policies: Policy[];
  requirements: Requirements;
  approvals: Approval[];
  audit: AuditEvent[];
  members: Member[];
}

const NOW = Date.now();
const MIN = 60_000;
const DAY = 86_400_000;
export const iso = (ms: number) => new Date(ms).toISOString();
const ago = (ms: number) => iso(NOW - ms);

// ---------- Rates (sample catalog; not authoritative provider pricing) ----------

interface RateSpec {
  provider: string;
  model: string;
  rates: [number, number | null, number | null, number] | null;
  version: string | null;
  status: PricingStatus;
}

const RATES: RateSpec[] = [
  {
    provider: "Anthropic",
    model: "claude-sonnet-4.5",
    rates: [3, 0.3, 3.75, 15],
    version: "2026-12-a",
    status: "priced",
  },
  {
    provider: "OpenAI",
    model: "gpt-5",
    rates: [1.25, 0.125, null, 10],
    version: "2026-12-a",
    status: "priced",
  },
  {
    provider: "OpenAI",
    model: "gpt-5-mini",
    rates: [0.25, 0.025, null, 2],
    version: "2026-11-b",
    status: "priced",
  },
  {
    provider: "Anthropic",
    model: "claude-haiku-4.5",
    rates: [1, 0.1, 1.25, 5],
    version: "2026-12-a",
    status: "priced",
  },
  {
    provider: "Agent OS",
    model: "local-test-provider",
    rates: [0, 0, 0, 0],
    version: null,
    status: "simulated",
  },
  {
    provider: "Self-hosted",
    model: "llama-3.3-70b",
    rates: null,
    version: null,
    status: "unpriced",
  },
];

function rateFor(model: string) {
  return RATES.find((r) => r.model === model) ?? RATES[RATES.length - 1]!;
}

function priceTokens(
  model: string,
  input: number,
  cacheRead: number,
  cacheWrite: number,
  output: number,
): string | null {
  const spec = rateFor(model);
  if (!spec.rates) return null;
  const [rin, rcr, rcw, rout] = spec.rates;
  const cost =
    (input * rin + cacheRead * (rcr ?? rin) + cacheWrite * (rcw ?? rin) + output * rout) / 1e6;
  return cost.toFixed(6);
}

function seedPriceVersions(createdBy: string): PriceVersion[] {
  const decimal = (v: number | null) => (v === null ? null : String(v));
  return RATES.filter((r) => r.rates).map((r, i) => {
    const [input, cacheRead, cacheWrite, output] = r.rates!;
    const effective = r.version?.startsWith("2026-12")
      ? "2026-12-01T00:00:00Z"
      : "2026-11-15T00:00:00Z";
    return {
      id: `00000000-0000-4000-8000-${String(i + 1).padStart(12, "0")}`,
      provider: r.provider,
      model: r.model,
      currency: "USD",
      effective_from: effective,
      rate_version: r.version ?? "simulated",
      rates: {
        input_uncached: decimal(input),
        cache_read: decimal(cacheRead),
        cache_write: decimal(cacheWrite),
        output: decimal(output),
      },
      revision: 1,
      unit: "per_million_tokens",
      note: r.status === "simulated" ? "Deterministic local provider; always free." : null,
      created_at: effective,
      created_by: createdBy,
    };
  });
}

// ---------- Tenant specs ----------

interface AgentSpec {
  name: string;
  description: string;
  source: AgentSource;
  protocol?: AgentProtocol;
  status: AgentStatus;
  owner: number;
  version: string | null;
  model?: string;
  channels: ChannelKind[];
  tags: string[];
  skills?: string[];
  /** Relative daily run volume for native agents. */
  volume?: number;
}

interface TenantSpec {
  slug: string;
  seed: number;
  people: PersonRef[];
  channels: ChannelKind[];
  brokenChannel?: ChannelKind;
  setupChannels: ChannelKind[];
  agents: AgentSpec[];
  usageScale: number;
  projects: string[];
  codexErrors: boolean;
}

const NORTHWIND_PEOPLE: PersonRef[] = [
  { id: "p_maria", name: "María López", team: "Finance" },
  { id: "p_daniel", name: "Daniel Ortiz", team: "People" },
  { id: "p_sofia", name: "Sofía Ramos", team: "IT" },
  { id: "p_lucia", name: "Lucía Fernández", team: "Legal" },
  { id: "p_marco", name: "Marco Bianchi", team: "Sales" },
  { id: DEV_USERS[1]!.id, name: "Grace Hopper", team: "Engineering" },
  { id: DEV_USERS[0]!.id, name: "Ada Lovelace", team: "Operations" },
  { id: DEV_USERS[5]!.id, name: "Linus Berg", team: "Engineering" },
  { id: "p_chen", name: "Wei Chen", team: "Support" },
];

const NORTHWIND: TenantSpec = {
  slug: "northwind",
  seed: 7,
  people: NORTHWIND_PEOPLE,
  channels: ["mcp", "copilot", "chatgpt", "claude", "teams", "slack", "custom"],
  brokenChannel: "slack",
  setupChannels: ["claude", "custom"],
  usageScale: 1,
  projects: [
    "agent-os",
    "billing-service",
    "data-platform",
    "web-checkout",
    "infra-terraform",
    "mobile-app",
  ],
  codexErrors: true,
  agents: [
    {
      name: "Invoice Triage",
      description:
        "Classifies supplier invoices and flags purchase-order mismatches for Finance review.",
      source: "native",
      status: "approved",
      owner: 0,
      version: "v3",
      model: "claude-sonnet-4.5",
      channels: ["mcp", "teams"],
      tags: ["finance", "erp"],
      skills: ["invoice-classification", "purchase-order-matching"],
      volume: 43,
    },
    {
      name: "HR Policy Assistant",
      description:
        "Answers leave, benefits and travel policy questions with citations to the handbook.",
      source: "native",
      status: "approved",
      owner: 1,
      version: "v5",
      model: "gpt-5",
      channels: ["chatgpt", "copilot"],
      tags: ["hr", "policy"],
      volume: 130,
    },
    {
      name: "IT Helpdesk Router",
      description:
        "Routes service-desk tickets to the right resolver group with a suggested priority.",
      source: "external",
      protocol: "a2a",
      status: "in_review",
      owner: 2,
      version: "1.2.0",
      channels: ["copilot"],
      tags: ["it", "tickets"],
    },
    {
      name: "Contract Clause Checker",
      description:
        "Compares contract clauses against the legal playbook and highlights deviations.",
      source: "native",
      status: "eval_failed",
      owner: 3,
      version: "v2",
      model: "claude-sonnet-4.5",
      channels: ["claude"],
      tags: ["legal"],
      volume: 8,
    },
    {
      name: "Sales Pipeline Coach",
      description: "Summarises deal risk from CRM notes and proposes the next best action.",
      source: "partner",
      status: "approved",
      owner: 4,
      version: "2.4.1",
      model: "claude-haiku-4.5",
      channels: ["claude", "slack"],
      tags: ["sales", "crm"],
      volume: 52,
    },
    {
      name: "Release Notes Writer",
      description: "Drafts release notes from merged pull requests and linked issues.",
      source: "external",
      protocol: "mcp",
      status: "approved",
      owner: 5,
      version: "0.9.1",
      channels: ["mcp"],
      tags: ["engineering"],
    },
    {
      name: "Expense Policy Q&A",
      description: "Explains expense limits and receipt rules for employees and approvers.",
      source: "native",
      status: "draft",
      owner: 0,
      version: null,
      model: "gpt-5-mini",
      channels: [],
      tags: ["finance", "policy"],
    },
    {
      name: "Onboarding Buddy",
      description: "Guides new joiners through their first two weeks of tasks and introductions.",
      source: "native",
      status: "withdrawn",
      owner: 1,
      version: "v2",
      model: "gpt-5-mini",
      channels: [],
      tags: ["hr"],
      volume: 3,
    },
    {
      name: "Incident Summarizer",
      description: "Turns incident channels and timelines into a blameless postmortem draft.",
      source: "native",
      status: "approved",
      owner: 7,
      version: "v7",
      model: "claude-sonnet-4.5",
      channels: ["mcp", "slack"],
      tags: ["sre", "engineering"],
      volume: 21,
    },
    {
      name: "Vendor Risk Screener",
      description: "Screens new vendors against sanctions lists and security questionnaires.",
      source: "native",
      status: "in_review",
      owner: 3,
      version: "v1",
      model: "gpt-5",
      channels: [],
      tags: ["legal", "procurement"],
      volume: 4,
    },
    {
      name: "Customer Reply Drafter",
      description: "Drafts first replies to support tickets in the customer's language and tone.",
      source: "native",
      status: "approved",
      owner: 8,
      version: "v4",
      model: "claude-haiku-4.5",
      channels: ["teams", "custom"],
      tags: ["support"],
      volume: 96,
    },
    {
      name: "Churn Signal Analyst",
      description: "Explains churn risk scores using product usage and support history.",
      source: "native",
      status: "approved",
      owner: 4,
      version: "v2",
      model: "gpt-5",
      channels: ["chatgpt"],
      tags: ["sales", "analytics"],
      volume: 12,
    },
    {
      name: "Access Request Reviewer",
      description: "Checks access requests against role policies and recommends approve or deny.",
      source: "native",
      status: "approved",
      owner: 2,
      version: "v3",
      model: "gpt-5-mini",
      channels: ["teams"],
      tags: ["it", "security"],
      volume: 37,
    },
    {
      name: "Procurement Intake",
      description: "Collects purchase request details and routes them to the right approver.",
      source: "native",
      status: "approved",
      owner: 0,
      version: "v1",
      model: "gpt-5-mini",
      channels: ["copilot"],
      tags: ["finance", "procurement"],
      volume: 18,
    },
    {
      name: "Code Review Assistant",
      description: "Reviews pull requests for security and style issues before human review.",
      source: "external",
      protocol: "mcp",
      status: "approved",
      owner: 5,
      version: "1.4.0",
      channels: ["mcp"],
      tags: ["engineering"],
    },
    {
      name: "Meeting Notes Synthesizer",
      description: "Produces decisions and action items from meeting transcripts.",
      source: "partner",
      status: "approved",
      owner: 6,
      version: "3.1.0",
      model: "llama-3.3-70b",
      channels: ["teams"],
      tags: ["productivity"],
      volume: 25,
    },
    {
      name: "Knowledge Base Curator",
      description: "Finds stale or duplicated help-centre articles and proposes merges.",
      source: "native",
      status: "approved",
      owner: 8,
      version: "v2",
      model: "local-test-provider",
      channels: ["mcp"],
      tags: ["support"],
      volume: 9,
    },
    {
      name: "Travel Booking Helper",
      description: "Books trips within policy using the travel agency's API.",
      source: "external",
      protocol: "a2a",
      status: "in_review",
      owner: 1,
      version: "0.4.2",
      channels: [],
      tags: ["hr", "travel"],
    },
    {
      name: "Forecast Explainer",
      description: "Explains month-end forecast variances in plain language.",
      source: "native",
      status: "eval_failed",
      owner: 0,
      version: "v1",
      model: "gpt-5",
      channels: [],
      tags: ["finance"],
      volume: 2,
    },
    {
      name: "Security Alert Triage",
      description: "Enriches SIEM alerts and groups related events into incidents.",
      source: "native",
      status: "approved",
      owner: 7,
      version: "v4",
      model: "claude-sonnet-4.5",
      channels: ["slack"],
      tags: ["security"],
      volume: 30,
    },
    {
      name: "Translation Reviewer",
      description: "Checks translated UI strings for terminology and tone consistency.",
      source: "partner",
      status: "approved",
      owner: 6,
      version: "1.0.3",
      model: "gpt-5-mini",
      channels: ["custom"],
      tags: ["localization"],
      volume: 6,
    },
    {
      name: "Data Catalog Search",
      description: "Answers where-is-this-data questions from the data catalog.",
      source: "external",
      protocol: "a2a",
      status: "approved",
      owner: 7,
      version: "2.0.0",
      channels: ["mcp"],
      tags: ["data"],
    },
    {
      name: "Survey Insights",
      description: "Summarises engagement survey comments into themes.",
      source: "native",
      status: "draft",
      owner: 1,
      version: null,
      model: "gpt-5-mini",
      channels: [],
      tags: ["hr"],
    },
    {
      name: "Quote Generator",
      description: "Builds sales quotes from the price book and discount rules.",
      source: "native",
      status: "approved",
      owner: 4,
      version: "v3",
      model: "gpt-5",
      channels: ["chatgpt"],
      tags: ["sales"],
      volume: 15,
    },
    {
      name: "Invoice Intake Triage",
      description:
        "Classifies supplier invoices and flags purchase-order mismatches for Operations review.",
      source: "external",
      status: "approved",
      owner: 6,
      version: "1.0.0",
      channels: [],
      tags: ["finance", "erp"],
      skills: ["invoice-classification", "purchase-order-matching"],
    },
  ],
};

const CONTOSO: TenantSpec = {
  slug: "contoso",
  seed: 19,
  people: [
    { id: DEV_USERS[3]!.id, name: "Maya Patel", team: "Store Operations" },
    { id: DEV_USERS[4]!.id, name: "Omar Haddad", team: "E-commerce" },
    { id: DEV_USERS[5]!.id, name: "Linus Berg", team: "E-commerce" },
    { id: "p_ines", name: "Inés Moreno", team: "Merchandising" },
  ],
  channels: ["mcp", "teams", "chatgpt"],
  setupChannels: ["chatgpt"],
  usageScale: 0.35,
  projects: ["storefront", "pos-sync", "catalog-pipeline"],
  codexErrors: false,
  agents: [
    {
      name: "Store Ops Assistant",
      description: "Answers store managers' questions about procedures and rota rules.",
      source: "native",
      status: "approved",
      owner: 0,
      version: "v2",
      model: "gpt-5-mini",
      channels: ["teams"],
      tags: ["stores"],
      volume: 60,
    },
    {
      name: "Returns Policy Bot",
      description: "Explains return eligibility and refund timelines to customers.",
      source: "native",
      status: "approved",
      owner: 1,
      version: "v6",
      model: "claude-haiku-4.5",
      channels: ["chatgpt", "mcp"],
      tags: ["customer"],
      volume: 140,
    },
    {
      name: "Inventory Forecaster",
      description: "Explains replenishment suggestions per store and category.",
      source: "native",
      status: "in_review",
      owner: 3,
      version: "v1",
      model: "gpt-5",
      channels: [],
      tags: ["inventory"],
      volume: 6,
    },
    {
      name: "Promo Copywriter",
      description: "Drafts promotional copy within brand guidelines.",
      source: "native",
      status: "draft",
      owner: 3,
      version: null,
      model: "claude-sonnet-4.5",
      channels: [],
      tags: ["marketing"],
    },
    {
      name: "Supplier Email Triage",
      description: "Sorts supplier emails into claims, delays and invoices.",
      source: "external",
      protocol: "a2a",
      status: "approved",
      owner: 2,
      version: "1.1.0",
      channels: ["mcp"],
      tags: ["suppliers"],
    },
    {
      name: "Shift Planner",
      description: "Proposes weekly shift plans from footfall forecasts.",
      source: "native",
      status: "approved",
      owner: 0,
      version: "v3",
      model: "gpt-5-mini",
      channels: ["teams"],
      tags: ["stores"],
      volume: 14,
    },
    {
      name: "Loss Prevention Analyst",
      description: "Highlights unusual refund and void patterns for review.",
      source: "partner",
      status: "approved",
      owner: 0,
      version: "2.2.0",
      model: "gpt-5",
      channels: [],
      tags: ["risk"],
      volume: 9,
    },
    {
      name: "Catalog Enricher",
      description: "Fills missing product attributes from supplier spec sheets.",
      source: "native",
      status: "approved",
      owner: 1,
      version: "v4",
      model: "claude-sonnet-4.5",
      channels: ["mcp"],
      tags: ["catalog"],
      volume: 20,
    },
  ],
};

export const TENANT_SPECS: Record<string, TenantSpec> = { northwind: NORTHWIND, contoso: CONTOSO };

// ---------- Builders ----------

const CHANNEL_NAMES: Record<ChannelKind, string> = {
  mcp: "MCP",
  copilot: "Copilot",
  chatgpt: "ChatGPT",
  claude: "Claude",
  teams: "Teams",
  slack: "Slack",
  custom: "Custom webhook",
};

const CHANNEL_DESCRIPTIONS: Record<ChannelKind, string> = {
  mcp: "Agent OS's MCP endpoint. Any MCP client can call published agents as tools.",
  copilot: "Publishes agents to Microsoft 365 Copilot as declarative agents.",
  chatgpt: "Publishes agents to ChatGPT workspaces as custom GPT actions.",
  claude: "Publishes agents to Claude through the tenant's MCP connector.",
  teams: "Publishes agents to Microsoft Teams as bots.",
  slack: "Publishes agents to a Slack workspace as an app.",
  custom: "Calls your own HTTPS endpoint with signed requests.",
};

function setupSteps(kind: ChannelKind, done: boolean): ChannelDetail["setup"] {
  const steps: Record<ChannelKind, [string, string][]> = {
    mcp: [
      [
        "Create a personal access token",
        "Tokens are tenant-scoped and expire after 90 days. Create one under your account menu.",
      ],
      [
        "Add the server to your MCP client",
        "Use the URL and transport below. Clients that support OAuth can sign in instead of using a token.",
      ],
      [
        "Call a published agent",
        "Each approved agent appears as a tool named after the agent. Calls run the exact published version.",
      ],
    ],
    copilot: [
      [
        "Connect the Microsoft 365 tenant",
        "An administrator of the Microsoft 365 tenant consents to the Agent OS app.",
      ],
      [
        "Publish an approved agent",
        "Agent OS generates the agent package for the approved version.",
      ],
      [
        "Make it available to users",
        "Assign the agent to users or groups in the Microsoft 365 admin center.",
      ],
    ],
    chatgpt: [
      [
        "Connect the ChatGPT workspace",
        "A workspace owner authorises Agent OS to manage GPT actions.",
      ],
      [
        "Publish an approved agent",
        "Agent OS registers the agent as an action with the published version pinned.",
      ],
      ["Share in the workspace", "Choose who can use the GPT in ChatGPT's sharing settings."],
    ],
    claude: [
      [
        "Connect the Claude organisation",
        "An organisation owner adds Agent OS's MCP server as a connector.",
      ],
      ["Choose the agents to expose", "Only agents approved for the Claude channel are listed."],
      [
        "Verify a test conversation",
        "Ask Claude to call one agent and check the run appears in Runs.",
      ],
    ],
    teams: [
      [
        "Upload the Teams app",
        "A Teams administrator uploads the Agent OS app package to the org catalog.",
      ],
      [
        "Publish an approved agent",
        "Each published agent becomes a bot users can add to chats and channels.",
      ],
      [
        "Check the conversation policy",
        "Confirm external sharing is off for internal-only agents.",
      ],
    ],
    slack: [
      [
        "Install the Slack app",
        "A workspace admin installs the Agent OS app and approves the scopes.",
      ],
      ["Publish an approved agent", "Agents appear as slash commands and app mentions."],
      [
        "Reconnect after token changes",
        "If the workspace token is revoked, reconnect to resume delivery.",
      ],
    ],
    custom: [
      ["Register your endpoint", "Provide an HTTPS URL. Plain HTTP endpoints are rejected."],
      [
        "Store the signing secret",
        "Agent OS signs every request; verify the signature before acting.",
      ],
      ["Send a test event", "Use Send test event to confirm your endpoint responds with 2xx."],
    ],
  };
  return steps[kind].map(([title, body], i) => ({ title, body, done: done || i === 0 }));
}

function semverHistory(latest: string): string[] {
  if (latest.startsWith("v")) {
    const n = Number(latest.slice(1));
    return Array.from({ length: n }, (_, i) => `v${n - i}`).slice(0, 6);
  }
  const [major, minor, patch] = latest.split(".").map(Number) as [number, number, number];
  const versions = [latest];
  if (patch > 0) versions.push(`${major}.${minor}.${patch - 1}`);
  if (minor > 0) versions.push(`${major}.${minor - 1}.0`);
  return versions;
}

const TOOLSETS: Record<string, ToolGrant[]> = {
  "Invoice Triage": [
    {
      name: "lookup_purchase_order",
      description: "Read-only · seeded ERP data · 5 s limit",
      access: "read",
      approval: "approved",
      enabled: true,
    },
    {
      name: "send_email",
      description: "Writes externally",
      access: "external",
      approval: "needs_approval",
      enabled: false,
    },
  ],
};

function defaultTools(spec: AgentSpec): ToolGrant[] {
  return (
    TOOLSETS[spec.name] ?? [
      {
        name: "search_knowledge_base",
        description: "Read-only · tenant knowledge base",
        access: "read",
        approval: "approved",
        enabled: true,
      },
      {
        name: "create_ticket",
        description: "Writes to the service desk",
        access: "write",
        approval: "needs_approval",
        enabled: false,
      },
    ]
  );
}

function slugify(name: string): string {
  return name
    .toLowerCase()
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/(^-|-$)/g, "");
}

export function seedTenant(slug: string): TenantData {
  const spec = TENANT_SPECS[slug]!;
  const r = rng(spec.seed);

  const channels: ChannelDetail[] = spec.channels.map((kind) => {
    const status =
      kind === spec.brokenChannel
        ? "error"
        : spec.setupChannels.includes(kind)
          ? "needs_setup"
          : "connected";
    return {
      id: kind,
      kind,
      name: CHANNEL_NAMES[kind],
      description: CHANNEL_DESCRIPTIONS[kind],
      status,
      publications: 0,
      last_published_at: null,
      error:
        status === "error"
          ? "The workspace token was revoked. Reconnect Slack to resume publishing."
          : null,
      setup: setupSteps(kind, status === "connected"),
      publications_list: [],
      mcp:
        kind === "mcp"
          ? {
              path: "/mcp",
              transport: "Streamable HTTP",
              auth: "Bearer token (tenant-scoped personal access token) or OAuth sign-in",
              tools: [],
            }
          : null,
    };
  });
  const channelRef = (kind: ChannelKind): ChannelRef => {
    const c = channels.find((x) => x.kind === kind)!;
    return { id: c.id, kind: c.kind, name: c.name };
  };

  const agents: AgentDetail[] = spec.agents.map((a, i) => {
    const owner = spec.people[a.owner]!;
    const id = `agt_${slugify(a.name)}`;
    const versions = a.version ? semverHistory(a.version) : [];
    const publishedDaysAgo = r.int(2, 30);
    const usable = spec.channels.length ? a.channels.filter((k) => spec.channels.includes(k)) : [];
    return {
      id,
      name: a.name,
      description: a.description,
      source: a.source,
      protocol: a.protocol ?? null,
      status: a.status,
      owner,
      latest_version: a.version,
      provider: a.model ? rateFor(a.model).provider : null,
      channels: usable.map(channelRef),
      tags: a.tags,
      usage_30d: null,
      updated_at: ago(publishedDaysAgo * DAY - i * 37 * MIN),
      created_at: ago((publishedDaysAgo + 40 + i) * DAY),
      endpoint_url:
        a.source === "external" ? `https://agents.${slug}.example/${slugify(a.name)}` : null,
      card_url:
        a.protocol === "a2a"
          ? `https://agents.${slug}.example/${slugify(a.name)}/.well-known/agent-card.json`
          : null,
      skills: a.skills
        ? a.skills.map((id) => ({ id, name: id.replaceAll("-", " "), description: a.description }))
        : a.source === "native"
          ? []
          : [
              { id: "primary", name: a.name, description: a.description },
              {
                id: "status",
                name: "Status check",
                description: "Reports whether the agent's dependencies are healthy.",
              },
            ],
      tools:
        a.source === "native"
          ? defaultTools(a).map((t) => ({ name: t.name, access: t.access }))
          : [],
      versions: versions.map((version, vi) => ({
        version,
        digest: `sha256:${r.hex(12)}`,
        status: vi === 0 ? (a.status === "withdrawn" ? "withdrawn" : "published") : "superseded",
        published_at: ago((publishedDaysAgo + vi * 9) * DAY),
        published_by: owner.name,
        notes:
          vi === 0 ? "Tightened instructions and added a saved test case." : "Maintenance release.",
      })),
      approvals:
        a.status === "approved" && a.version
          ? usable.map((kind) => ({
              channel: channelRef(kind),
              version: a.version!,
              approved_at: ago((publishedDaysAgo - 1) * DAY),
              approved_by: spec.people[spec.people.length > 6 ? 6 : 0]!.name,
            }))
          : [],
      draft_id: null,
    };
  });

  // Usage: hourly-aggregated records for 90 days.
  const usage: MockUsageRecord[] = [];
  let recordId = 1;
  const pushRecord = (
    at: number,
    source: UsageSource,
    model: string,
    events: number,
    perEvent: [number, number, number, number],
    agent: AgentDetail | null,
    team: string | null,
  ) => {
    const [ui, cr, cw, out] = perEvent.map((v) =>
      Math.round(v * events * (0.8 + r.next() * 0.4)),
    ) as [number, number, number, number];
    const rate = rateFor(model);
    const failed = source === "native" ? Math.round(events * (r.next() * 0.04)) : 0;
    usage.push({
      id: `usg_${String(recordId++).padStart(5, "0")}`,
      occurred_at: iso(at),
      source,
      agent: agent ? { id: agent.id, name: agent.name } : null,
      agent_version: agent?.latest_version ? versionNumber(agent, agent.latest_version) : null,
      team,
      provider: rate.provider,
      model,
      events,
      uncached_input: ui,
      cache_read: cr,
      cache_write: cw,
      output: out,
      cost: priceTokens(model, ui, cr, cw, out),
      pricing_status: rate.status,
      rate_version: rate.version,
      succeeded: events - failed,
      latency_ms: source === "native" ? r.int(900, 5200) : 0,
    });
  };

  const today = new Date(NOW);
  today.setUTCHours(0, 0, 0, 0);
  const metered = agents.filter(
    (a, i) => spec.agents[i]!.volume && spec.agents[i]!.model && a.latest_version,
  );
  for (let d = 89; d >= 0; d--) {
    const dayStart = today.getTime() - d * DAY;
    const weekday = new Date(dayStart).getUTCDay();
    const weekend = weekday === 0 || weekday === 6 ? 0.35 : 1;
    const wave = 0.75 + 0.5 * Math.abs(Math.sin(d / 5));
    const factor = weekend * wave * spec.usageScale;
    const hours = d === 0 ? Math.max(1, new Date(NOW).getUTCHours()) : 24;
    for (const agent of metered) {
      const agentSpec = spec.agents[agents.indexOf(agent)]!;
      const runs = Math.round(
        (((agentSpec.volume ?? 0) * factor * hours) / 24) * (0.7 + r.next() * 0.6),
      );
      if (runs <= 0) continue;
      pushRecord(
        dayStart + r.int(0, hours - 1) * 3_600_000 + r.int(0, 59) * MIN,
        "native",
        agentSpec.model!,
        runs,
        [5200, 2400, 300, 520],
        agent,
        agent.owner.team,
      );
    }
    const ccSessions = Math.round(14 * factor * (hours / 24) * (0.7 + r.next() * 0.6));
    if (ccSessions > 0) {
      pushRecord(
        dayStart + r.int(8, Math.max(8, hours - 1)) * 3_600_000,
        "claude_code",
        "claude-sonnet-4.5",
        Math.ceil(ccSessions * 0.8),
        [38_000, 420_000, 22_000, 14_500],
        null,
        "Engineering",
      );
      pushRecord(
        dayStart + r.int(8, Math.max(8, hours - 1)) * 3_600_000,
        "claude_code",
        "claude-haiku-4.5",
        Math.max(1, Math.floor(ccSessions * 0.4)),
        [30_000, 180_000, 9_000, 7_000],
        null,
        "Engineering",
      );
    }
    const codexSessions = Math.round(9 * factor * (hours / 24) * (0.7 + r.next() * 0.6));
    if (codexSessions > 0) {
      pushRecord(
        dayStart + r.int(9, Math.max(9, hours - 1)) * 3_600_000,
        "codex",
        r.next() > 0.3 ? "gpt-5" : "gpt-5-mini",
        codexSessions,
        [52_000, 210_000, 0, 11_000],
        null,
        "Engineering",
      );
    }
  }
  usage.sort((a, b) => b.occurred_at.localeCompare(a.occurred_at));

  // Per-agent 30-day usage on registry rows comes from the same records.
  const since30 = NOW - 30 * DAY;
  for (const agent of agents) {
    const records = usage.filter(
      (u) => u.agent?.id === agent.id && Date.parse(u.occurred_at) >= since30,
    );
    if (agent.source === "external") {
      agent.usage_30d = {
        runs: r.int(80, 900),
        cost: null,
        currency: "USD",
        pricing_status: "unpriced",
        rate_version: null,
      };
    } else {
      const runs = records.reduce((s, u) => s + u.events, 0);
      const statuses = new Set(records.map((u) => u.pricing_status));
      const costs = records.map((u) => u.cost);
      agent.usage_30d = {
        runs,
        cost: costs.includes(null) ? null : costs.reduce((s, c) => s + Number(c), 0).toFixed(2),
        currency: "USD",
        pricing_status: statuses.size > 1 ? "mixed" : (statuses.values().next().value ?? "priced"),
        rate_version: "2026-12",
      };
    }
  }

  // Runs: recent individual executions.
  const runs: RunDetail[] = [];
  const runnable = agents.filter((a) => a.latest_version && a.status !== "draft");
  for (let i = 0; i < (slug === "northwind" ? 140 : 40); i++) {
    const agent = r.pick(runnable);
    const agentSpec = spec.agents[agents.indexOf(agent)]!;
    const roll = r.next();
    const status: RunStatus =
      i < 2 ? "running" : roll < 0.9 ? "succeeded" : roll < 0.95 ? "failed" : "timed_out";
    const model = agentSpec.model ?? "external";
    const inTok = r.int(600, 4800);
    const outTok = r.int(60, 900);
    const duration =
      status === "timed_out" ? 30_000 : status === "running" ? null : r.int(500, 6000);
    const channelName = agent.channels.length
      ? r.pick(agent.channels).name
      : r.pick(["API", "Playground"]);
    const rate = rateFor(model);
    runs.push({
      id: `run_${r.hex(6)}`,
      agent_id: agent.id,
      agent_name: agent.name,
      version_label: agent.latest_version!,
      version: agent.latest_version,
      draft_revision: null,
      digest: agent.versions[0]?.digest ?? null,
      channel: channelName,
      mode: model === "local-test-provider" ? "deterministic" : "live",
      model: agent.source === "external" ? "remote agent" : model,
      status,
      started_at: ago(i * 17 * MIN + r.int(0, 600) * 1000),
      duration_ms: duration,
      input_tokens: agent.source === "external" ? 0 : inTok,
      output_tokens: agent.source === "external" ? 0 : outTok,
      tool_calls: r.int(0, 3),
      cost: agent.source === "external" ? null : priceTokens(model, inTok, 0, 0, outTok),
      currency: "USD",
      pricing_status: agent.source === "external" ? "unpriced" : rate.status,
      output: status === "succeeded" ? '{\n  "result": "ok"\n}' : null,
      error:
        status === "failed"
          ? {
              code: "tool_error",
              message: "Tool lookup_purchase_order returned 503 from the ERP sandbox.",
            }
          : status === "timed_out"
            ? { code: "timeout", message: "The run exceeded its 30 s limit." }
            : null,
      steps: [
        {
          id: "s1",
          kind: "model",
          name: model,
          status: "ok",
          offset_ms: 0,
          duration_ms: Math.round((duration ?? 800) * 0.55),
          detail: `${inTok} input tokens`,
        },
        ...(agentSpec.source === "native"
          ? [
              {
                id: "s2",
                kind: "tool" as const,
                name: defaultTools(agentSpec)[0]!.name,
                status: status === "failed" ? ("error" as const) : ("ok" as const),
                offset_ms: Math.round((duration ?? 800) * 0.55),
                duration_ms: Math.round((duration ?? 800) * 0.3),
                detail: "Arguments are not stored.",
              },
            ]
          : []),
        {
          id: "s3",
          kind: "model",
          name: model,
          status: "ok",
          offset_ms: Math.round((duration ?? 800) * 0.85),
          duration_ms: Math.round((duration ?? 800) * 0.15),
          detail: `${outTok} output tokens`,
        },
      ],
    });
  }

  // Studio drafts for native agents that have one.
  const drafts: Draft[] = agents
    .filter(
      (a) =>
        a.source === "native" &&
        (a.status === "draft" ||
          [
            "Invoice Triage",
            "Incident Summarizer",
            "Contract Clause Checker",
            "Catalog Enricher",
          ].includes(a.name)),
    )
    .map((agent, i) => {
      const agentSpec = spec.agents[agents.indexOf(agent)]!;
      const base = agent.latest_version;
      const next = base ? `v${Number(base.replace(/^v/, "").split(".")[0]) + 1}` : "v1";
      const draft: Draft = {
        id: `drf_${slugify(agent.name)}`,
        agent_id: agent.id,
        name: agent.name,
        team: agent.owner.team,
        owner: agent.owner,
        draft_version: next,
        base_version: base,
        revision: 3 + i,
        requires_approval: true,
        updated_at: ago((i + 1) * 95 * MIN),
        updated_by: agent.owner.name,
        definition: {
          description: agent.description,
          instructions:
            agent.name === "Invoice Triage"
              ? "You review supplier invoices for the Finance team.\n\n1. Extract supplier, invoice number, total and currency.\n2. Look up the purchase order with lookup_purchase_order.\n3. Return match, mismatch or needs_review with a one-line reason.\nNever approve payment. Never invent a PO number."
              : `You are ${agent.name}. ${agent.description}\n\nAnswer only from the tools and documents you are given. If unsure, say so and suggest who to contact.`,
          model: agentSpec.model ?? "gpt-5-mini",
          fallback: "local-test-provider",
          tools: defaultTools(agentSpec),
          input_schema:
            agent.name === "Invoice Triage"
              ? '{ "invoice_text": string, "supplier_id"?: string }'
              : '{ "question": string }',
        },
        saved_cases:
          agent.name === "Invoice Triage"
            ? [
                {
                  id: "case_po_mismatch",
                  name: "PO mismatch",
                  input:
                    '{\n  "invoice_text": "INV-20931 · Northwind Supplies · Total EUR 4,180.00 · PO 7781",\n  "supplier_id": "SUP-0142"\n}',
                },
                {
                  id: "case_clean",
                  name: "Clean match",
                  input:
                    '{\n  "invoice_text": "INV-20977 · Fabrikam · Total EUR 980.00 · PO 7790"\n}',
                },
              ]
            : [
                {
                  id: "case_basic",
                  name: "Basic question",
                  input: '{\n  "question": "What can you help me with?"\n}',
                },
              ],
      };
      agent.draft_id = draft.id;
      return draft;
    });

  // Marketplace: tenant's approved agents plus partner listings.
  const listings: Listing[] = [
    ...agents
      .filter((a) => a.status === "approved" && a.source !== "external")
      .slice(0, slug === "northwind" ? 7 : 3)
      .map((a, i) => ({
        id: `lst_${slugify(a.name)}`,
        agent_id: a.id,
        name: a.name,
        summary: a.description,
        publisher: a.source === "partner" ? "Partner" : a.owner.team,
        category: a.owner.team,
        version: a.latest_version!,
        source: a.source,
        installs: 4 + ((i * 7) % 23),
        installed: true,
        verified: true,
        channels: a.channels,
        updated_at: a.updated_at,
      })),
    ...[
      [
        "Accessibility Auditor",
        "Checks web pages against WCAG 2.2 AA and explains each failure.",
        "Parser",
        "Engineering",
      ],
      [
        "SQL Explainer",
        "Explains slow queries and suggests indexes for PostgreSQL.",
        "Parser",
        "Engineering",
      ],
      [
        "Contract Redliner",
        "Suggests redlines for NDAs using your clause library.",
        "LegalWorks",
        "Legal",
      ],
      [
        "Policy Q&A Starter",
        "Template for answering questions from a policy handbook with citations.",
        "Parser",
        "People",
      ],
    ].map(([name, summary, publisher, category], i) => ({
      id: `lst_${slugify(name!)}`,
      agent_id: `agt_${slugify(name!)}`,
      name: name!,
      summary: summary!,
      publisher: publisher!,
      category: category!,
      version: `1.${i}.0`,
      source: "partner" as const,
      installs: 30 + i * 11,
      installed: false,
      verified: publisher === "Parser",
      channels: [],
      updated_at: ago((i + 3) * DAY),
    })),
  ];

  // Ingestion (contracts/http/ingestion/v1): sources, their last import, quarantine, sessions, projects.
  const claudeId = r.uuid();
  const codexId = r.uuid();
  const projects: Project[] = (["claude_code", "codex"] as const).flatMap((kind) =>
    spec.projects
      .slice(0, kind === "codex" ? Math.max(1, spec.projects.length - 2) : undefined)
      .map((label, i) => ({
        project_key: `prj_${r.hex(20)}`,
        kind,
        label: `${slug}/${label}`,
        alias: null,
        repository: `${slug}/${label}`,
        remote_host: "github.com",
        branch: i === 0 ? "main" : "feat/cleanup",
        agent_id: kind === "claude_code" && i === 0 ? (metered[0]?.id ?? null) : null,
        session_count: 0,
      })),
  );
  const importers = DEV_USERS.filter((u) => u.memberships.some((m) => m.tenant === slug));
  const sessions: IngestedSession[] = usage
    .filter((u) => u.source !== "native")
    .slice(0, 120)
    .map((u, i) => {
      const kind = u.source as "claude_code" | "codex";
      const options = projects.filter((p) => p.kind === kind);
      const project = options[r.int(0, options.length - 1)]!;
      project.session_count += 1;
      const messages = r.int(12, 240);
      u.session_id = r.uuid();
      u.imported_by = importers[i % Math.max(importers.length, 1)]?.id;
      return {
        id: r.uuid(),
        session_id: u.session_id,
        kind,
        agent_id: project.agent_id,
        mapping: project.agent_id ? "project" : "unmapped",
        project_key: project.project_key,
        project_label: project.label,
        models: [u.model],
        started_at: u.occurred_at,
        ended_at: iso(Date.parse(u.occurred_at) + r.int(4, 90) * MIN),
        message_count: messages,
        tool_call_count: Math.round(messages * 0.4),
        tool_names: kind === "codex" ? ["shell", "apply_patch"] : ["Read", "Edit", "Bash"],
        usage_record_count: r.int(4, 60),
        tokens: {
          input_uncached: u.uncached_input,
          cache_read: u.cache_read,
          cache_write: u.cache_write,
          output: u.output,
          reasoning: null,
        },
        revision: 1,
        source_ids: [kind === "codex" ? codexId : claudeId],
        imported_by: u.imported_by ?? null,
      };
    });
  // Every record names a person: who started the native runs (someone on the agent owner's
  // team) or who the session was imported for. Imported spend lands on that person's team.
  usage.forEach((u, i) => {
    const teammates = spec.people.filter((p) => p.team === u.team);
    const pool = teammates.length ? teammates : spec.people;
    if (u.source === "native") u.initiated_by = pool[i % pool.length]!.id;
    else u.imported_by ??= pool[i % pool.length]!.id;
    const team = spec.people.find((p) => p.id === (u.imported_by ?? u.initiated_by))?.team;
    if (u.source !== "native" && team) u.team = team;
  });
  const totals = (kind: "claude_code" | "codex"): Counts => {
    const events = usage.filter((u) => u.source === kind).reduce((s, u) => s + u.events, 0);
    return { accepted: events * 23, duplicate: events * 2, failed: 0, skipped: events };
  };
  const importRun = (
    sourceId: string,
    at: number,
    accepted: number,
    error: ActionableError | null,
  ): ImportRun => ({
    id: r.uuid(),
    source_id: sourceId,
    mode: "poll",
    status: error ? "failed" : "succeeded",
    requested_at: iso(at),
    started_at: iso(at + 2_000),
    finished_at: iso(at + 9_000),
    counts: { accepted, duplicate: error ? 0 : r.int(0, 40), failed: 0, skipped: error ? 0 : 1 },
    files: error
      ? { seen: 0, read: 0, skipped: 0, rotated: 0 }
      : { seen: 48, read: 6, skipped: 42, rotated: 0 },
    usage_recorded: accepted,
    error,
  });
  const quarantined = (
    sourceId: string,
    code: QuarantineEntry["code"],
    detail: string,
    i: number,
  ) => ({
    id: r.uuid(),
    source_id: sourceId,
    file_id: r.uuid(),
    generation: 1,
    line: r.int(12, 900),
    byte_offset: r.int(1_000, 900_000),
    size_bytes: r.int(200, 4_000),
    digest: r.hex(32),
    first_seen_at: ago((i + 1) * 47 * MIN),
    code,
    detail,
  });
  const codexError: ActionableError | null = spec.codexErrors
    ? {
        action: "check_mount",
        code: "root_unavailable",
        message: "The Codex sessions folder is not mounted in the ingestion service.",
      }
    : null;
  const claudeRun = importRun(claudeId, NOW - 3 * MIN, 12, null);
  const codexRun = importRun(codexId, NOW - (codexError ? 41 * MIN : 2 * DAY), 0, codexError);
  const quarantine: QuarantineEntry[] = [
    quarantined(
      claudeId,
      "unsupported_shape",
      "Transcript uses a format this parser cannot read yet.",
      0,
    ),
    quarantined(
      claudeId,
      "invalid_json",
      "Line is not valid JSON; the file may still be written.",
      1,
    ),
    quarantined(claudeId, "invalid_timestamp", "Timestamp is not ISO 8601.", 2),
    ...(codexError
      ? [
          quarantined(
            codexId,
            "invalid_json",
            "Line is not valid JSON; the file may still be written.",
            3,
          ),
        ]
      : []),
  ];
  const sources: Source[] = [
    {
      id: claudeId,
      kind: "claude_code",
      name: "Claude Code",
      enabled: true,
      root: "claude-code",
      agent_id: null,
      poll_interval_seconds: 900,
      created_at: ago(80 * DAY),
      updated_at: ago(3 * MIN),
      status: {
        state: "ok",
        error: null,
        files_tracked: 48,
        last_attempt_at: claudeRun.requested_at,
        last_sync_at: claudeRun.finished_at,
        next_poll_at: iso(NOW + 12 * MIN),
        pending_bytes: 0,
        quarantined: 3,
        last_run: claudeRun,
        totals: totals("claude_code"),
      },
    },
    {
      id: codexId,
      kind: "codex",
      name: "Codex",
      enabled: Boolean(codexError),
      root: "codex",
      agent_id: null,
      poll_interval_seconds: 900,
      created_at: ago(60 * DAY),
      updated_at: ago(41 * MIN),
      status: {
        state: codexError ? "error" : "disabled",
        error: codexError,
        files_tracked: codexError ? 31 : 0,
        last_attempt_at: codexRun.requested_at,
        last_sync_at: codexError ? ago(2 * DAY) : codexRun.finished_at,
        next_poll_at: codexError ? iso(NOW + 19 * MIN) : null,
        pending_bytes: codexError ? 182_400 : 0,
        quarantined: codexError ? 1 : 0,
        last_run: codexRun,
        totals: totals("codex"),
      },
    },
  ];
  const imports = [claudeRun, codexRun];

  // Budgets: monthly, advisory, spend from this month's records.
  const monthStart = new Date(NOW);
  monthStart.setUTCDate(1);
  monthStart.setUTCHours(0, 0, 0, 0);
  const spentBy = (team: string | null) =>
    usage
      .filter(
        (u) =>
          Date.parse(u.occurred_at) >= monthStart.getTime() && (team === null || u.team === team),
      )
      .reduce((s, u) => s + Number(u.cost ?? 0), 0);
  const budgetSpecs: [string, number][] =
    slug === "northwind"
      ? [
          ["Finance", 0.69],
          ["People", 0.94],
          ["Engineering", 0.33],
          ["Legal", 0.19],
          ["Sales", 0.58],
        ]
      : [
          ["Store Operations", 0.4],
          ["E-commerce", 0.81],
        ];
  const budgets: MockBudget[] = budgetSpecs.map(([team, ratio], i) => {
    const limit = Math.max(50, Math.ceil(spentBy(team) / ratio / 25) * 25);
    return {
      id: r.uuid(),
      name: team,
      scope: "team",
      scope_value: team,
      currency: "USD",
      monthly_limit: limit.toFixed(2),
      thresholds: [50, 80, 100],
      enforcement: "advisory",
      status: "active",
      created_at: ago((60 - i) * DAY),
      created_by: spec.people[0]!.id,
      updated_at: ago((10 - i) * DAY),
    };
  });
  const allocations: Allocation[] = agents
    .filter((a) => a.source === "native" && a.owner.team)
    .map((a) => ({
      agent_id: a.id,
      team: a.owner.team!,
      updated_at: a.updated_at,
      updated_by: spec.people[0]!.id,
    }));

  // Evaluations (contracts/http/evaluations/v1).
  const tenantId = DEV_TENANTS.find((t) => t.slug === slug)!.id;
  const suiteAgents = agents
    .filter((a) => a.source === "native" && a.latest_version)
    .slice(0, slug === "northwind" ? 7 : 3);
  const datasets: Dataset[] = [];
  const cases: EvalCase[] = [];
  const evalRuns: EvalRun[] = [];
  const SUITE_NAMES = [
    "PO matching",
    "Policy answers",
    "Clause risk",
    "Postmortem quality",
    "Tone and accuracy",
    "Variance explanations",
    "Routing accuracy",
  ];
  suiteAgents.forEach((agent, i) => {
    const count = [24, 40, 18, 12, 30, 10, 16][i % 7]!;
    const name = SUITE_NAMES[i % 7]!;
    const datasetId = r.uuid();
    const createdAt = ago((40 + i) * DAY);
    const revision = 1 + (i % 3);
    const datasetCases: EvalCase[] = Array.from({ length: count }, (_, k) => ({
      id: r.uuid(),
      dataset_id: datasetId,
      name: `${name} ${String(k + 1).padStart(2, "0")}`,
      input: { text: `Synthetic case ${k + 1} for ${agent.name}.` },
      check:
        k % 3 === 2
          ? {
              kind: "structured_fields",
              version: 1,
              spec: { fields: { "result.status": "match" } },
            }
          : {
              kind: "exact_match",
              version: 1,
              spec: { expected: "match", trim: true, case_sensitive: false },
            },
      archived: false,
      created_at: createdAt,
    }));
    cases.push(...datasetCases);
    datasets.push({
      id: datasetId,
      tenant_id: tenantId,
      agent_id: agent.id,
      name,
      description: `Saved cases that check ${agent.name} before each release.`,
      revision,
      case_count: count,
      created_by: agent.owner.id,
      created_at: createdAt,
      updated_at: ago((i + 2) * DAY),
    });
    agent.versions.slice(0, 3).forEach((v, k) => {
      const failing = agent.status === "eval_failed" && k === 0;
      const failed = failing ? Math.max(2, Math.round(count * 0.25)) : k === 2 ? 1 : 0;
      const startedAgo = (k * 3 + i) * DAY + 2 * 3_600_000;
      evalRuns.push({
        id: r.uuid(),
        tenant_id: tenantId,
        dataset_id: datasetId,
        dataset_revision: revision,
        agent_id: agent.id,
        agent_version: versionNumber(agent, v.version),
        agent_digest: v.digest,
        mode: i === 0 && k === 0 ? "live" : "supplied",
        outcome: failed ? "failed" : "passed",
        total: count,
        passed: count - failed,
        failed,
        errored: 0,
        pass_rate: ((count - failed) / count).toFixed(4),
        created_by: agent.owner.id,
        created_at: ago(startedAgo),
        completed_at: ago(startedAgo - 4 * MIN),
        results: datasetCases.map((c, ci) => ({
          case_id: c.id,
          case_name: c.name,
          status: ci < failed ? ("failed" as const) : ("passed" as const),
          check_kind: c.check.kind,
          check_version: c.check.version,
          issues:
            ci < failed
              ? [
                  {
                    field: c.check.kind === "exact_match" ? "output" : "result.status",
                    issue: "mismatch",
                  },
                ]
              : [],
          output_digest: `sha256:${r.hex(64)}`,
        })),
      });
    });
  });
  evalRuns.sort((a, b) => b.created_at.localeCompare(a.created_at));

  // Governance (contracts/http/governance/v1).
  const approver = spec.people.find((p) => p.team === "Operations") ?? spec.people[0]!;
  const policy = (
    name: string,
    action: Policy["action"],
    scope: string,
    requireEval: boolean,
    revision: number,
    enabled = true,
  ): Policy => ({
    id: r.uuid(),
    tenant_id: tenantId,
    name,
    action,
    scope,
    require_passing_evaluation: requireEval,
    evaluation_suite_id: null,
    enabled,
    revision,
    created_by: approver.id,
    created_at: ago(90 * DAY),
    updated_at: ago(revision > 1 ? 12 * DAY : 90 * DAY),
  });
  const policies: Policy[] = [
    policy("Channel publishing", "agent.distribute", "*", true, 2),
    policy("MCP exposure", "agent.distribute", "mcp", true, 1),
    policy("Marketplace listing", "agent.list", "*", false, 1),
    policy("Runtime execution", "agent.execute", "*", false, 1, false),
  ];
  policies[1]!.evaluation_suite_id = datasets[0]?.id ?? null;
  const requirements: Requirements = {
    tenant_id: tenantId,
    required_actions: ["agent.distribute", "agent.list"],
    source: "static",
  };
  const audit: AuditEvent[] = [];
  const approvals: Approval[] = [];
  const evalData = { evalRuns };
  for (const agent of agents) {
    if (!agent.latest_version) continue;
    const channel = agent.channels[0] ?? channelRef(spec.channels[1] ?? spec.channels[0]!);
    const version = versionNumber(agent, agent.latest_version);
    const base = {
      tenant_id: tenantId,
      agent_id: agent.id,
      agent_version: version,
      digest: agent.versions[0]?.digest ?? null,
      action: "agent.distribute" as const,
      scope: channel.id,
      justification:
        agent.source === "native"
          ? "Instructions tightened; one tool added."
          : `Agent Card ${agent.latest_version} imported from the publisher.`,
      requested_by: agent.owner.id,
      evaluation: evidenceFor(evalData, agent.id, version),
    };
    const applied = policyFor(policies, "agent.distribute", channel.id);
    if (agent.status === "in_review") {
      approvals.push({
        ...base,
        id: r.uuid(),
        status: "pending",
        requested_at: ago(r.int(1, 30) * 3_600_000),
        decided_by: null,
        decided_at: null,
        decision_note: null,
        policy_id: null,
        policy_revision: null,
      });
    } else if (["approved", "eval_failed", "withdrawn"].includes(agent.status)) {
      const status =
        agent.status === "approved"
          ? ("approved" as const)
          : agent.status === "withdrawn"
            ? ("revoked" as const)
            : ("rejected" as const);
      approvals.push({
        ...base,
        id: r.uuid(),
        status,
        requested_at: agent.versions[0]?.published_at ?? ago(5 * DAY),
        decided_by: approver.id,
        decided_at: agent.updated_at,
        decision_note:
          status === "approved"
            ? "Evaluation evidence reviewed."
            : status === "revoked"
              ? "Agent withdrawn by its owner."
              : "Evaluation failures must be fixed first.",
        policy_id: applied?.id ?? null,
        policy_revision: applied?.revision ?? null,
      });
    }
  }
  if (slug === "northwind") {
    const invoice = agents[0]!;
    const version = versionNumber(invoice, invoice.latest_version!);
    approvals.unshift({
      id: r.uuid(),
      tenant_id: tenantId,
      agent_id: invoice.id,
      agent_version: version,
      digest: invoice.versions[0]!.digest,
      action: "agent.distribute",
      scope: channelRef("copilot").id,
      status: "pending",
      justification: "Same version as approved for Teams; new channel only.",
      requested_by: invoice.owner.id,
      requested_at: ago(2 * 3_600_000),
      decided_by: null,
      decided_at: null,
      decision_note: null,
      policy_id: null,
      policy_revision: null,
      evaluation: evidenceFor(evalData, invoice.id, version),
    });
  }
  approvals.sort((a, b) => b.requested_at.localeCompare(a.requested_at));
  const auditData = { audit };
  for (const p of policies)
    recordAudit(
      auditData,
      tenantId,
      {
        occurred_at: p.created_at,
        actor: p.created_by,
        action: "policy.created",
        resource_type: "policy",
        resource_id: p.id,
        details: { name: p.name, action: p.action, scope: p.scope },
      },
      r.uuid(),
    );
  for (const a of approvals) {
    const details = { agent_id: a.agent_id, agent_version: a.agent_version, scope: a.scope };
    recordAudit(
      auditData,
      tenantId,
      {
        occurred_at: a.requested_at,
        actor: a.requested_by,
        action: "approval.requested",
        resource_type: "approval",
        resource_id: a.id,
        details,
      },
      r.uuid(),
    );
    if (a.decided_by && a.decided_at)
      recordAudit(
        auditData,
        tenantId,
        {
          occurred_at: a.decided_at,
          actor: a.decided_by,
          action: `approval.${a.status}` as AuditEvent["action"],
          resource_type: "approval",
          resource_id: a.id,
          details,
        },
        r.uuid(),
      );
  }
  audit.sort((a, b) => b.occurred_at.localeCompare(a.occurred_at));

  // Publications per channel from approvals.
  for (const agent of agents) {
    for (const approval of agent.approvals) {
      const channel = channels.find((c) => c.id === approval.channel.id)!;
      channel.publications_list.push({
        id: `pub_${r.hex(6)}`,
        agent_id: agent.id,
        agent_name: agent.name,
        version: approval.version,
        status: channel.status === "error" ? "failed" : "live",
        published_at: approval.approved_at,
        published_by: agent.owner.name,
      });
    }
  }
  for (const channel of channels) {
    channel.publications = channel.publications_list.length;
    channel.last_published_at =
      channel.publications_list
        .map((p) => p.published_at)
        .sort()
        .at(-1) ?? null;
    if (channel.mcp)
      channel.mcp.tools = channel.publications_list.map((p) =>
        slugify(p.agent_name).replace(/-/g, "_"),
      );
  }

  const memberUsers = DEV_USERS.filter((u) => u.memberships.some((m) => m.tenant === slug));
  const members: Member[] = [
    ...memberUsers.map((u, i) => ({
      user_id: u.id,
      name: u.name,
      email: u.email,
      role: u.memberships.find((m) => m.tenant === slug)!.role,
      joined_at: ago((120 - i * 9) * DAY),
      last_active_at: ago((i + 1) * 47 * MIN),
    })),
    ...spec.people
      .filter((p) => !memberUsers.some((u) => u.id === p.id))
      .map((p, i) => ({
        user_id: p.id,
        name: p.name,
        email: `${p.name
          .split(" ")[0]!
          .toLowerCase()
          .normalize("NFD")
          .replace(/[^a-z]/g, "")}@${slug}.example`,
        role: "builder" as const,
        joined_at: ago((90 - i * 7) * DAY),
        last_active_at: i % 3 === 2 ? null : ago((i + 2) * 5 * 3_600_000),
      })),
  ];

  return {
    slug,
    people: spec.people,
    channels,
    agents,
    listings,
    drafts,
    runs,
    usage,
    sources,
    imports,
    quarantine,
    sessions,
    projects,
    budgets,
    priceVersions: seedPriceVersions(spec.people[0]!.id),
    allocations,
    datasets,
    cases,
    policies,
    requirements,
    audit,
    evalRuns,
    approvals,
    members,
  };
}

export { hash, priceTokens, rateFor };
