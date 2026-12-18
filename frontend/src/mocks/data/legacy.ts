/**
 * AGENTOS_MOCK_LAYER — the sample-data model the mock seed is written in. Handlers map it to the
 * published contract shapes (see ./state.ts); nothing outside src/mocks uses these types.
 */
import type { DecimalString, PricingStatus } from "@/lib/api/types";
import type { Role } from "@/lib/auth/types";

export type AgentSource = "native" | "external" | "partner";

export type AgentProtocol = "a2a" | "mcp" | "openapi";

export type AgentStatus = "draft" | "in_review" | "approved" | "eval_failed" | "withdrawn";

export type ChannelKind = "mcp" | "copilot" | "chatgpt" | "claude" | "teams" | "slack" | "custom";

export interface PersonRef {
  id: string;
  name: string;
  team: string;
}

export interface ChannelRef {
  id: string;
  kind: ChannelKind;
  name: string;
}

export interface AgentUsage {
  runs: number;
  /** Null when the agent is not metered (external agents report no token usage). */
  cost: DecimalString | null;
  currency: string;
  pricing_status: PricingStatus;
  rate_version: string | null;
}

export interface AgentSummary {
  id: string;
  name: string;
  description: string;
  source: AgentSource;
  protocol: AgentProtocol | null;
  status: AgentStatus;
  owner: PersonRef;
  latest_version: string | null;
  provider: string | null;
  channels: ChannelRef[];
  tags: string[];
  /** Last 30 days; null when observability/FinOps are not available. */
  usage_30d: AgentUsage | null;
  updated_at: string;
}

export interface AgentVersion {
  version: string;
  digest: string;
  status: "published" | "superseded" | "withdrawn";
  published_at: string;
  published_by: string;
  notes: string;
}

export interface ChannelApproval {
  channel: ChannelRef;
  version: string;
  approved_at: string;
  approved_by: string;
}

export interface AgentDetail extends AgentSummary {
  created_at: string;
  endpoint_url: string | null;
  card_url: string | null;
  skills: { id: string; name: string; description: string }[];
  tools: { name: string; access: "read" | "write" | "external" }[];
  versions: AgentVersion[];
  approvals: ChannelApproval[];
  draft_id: string | null;
}

export type RunStatus = "queued" | "running" | "succeeded" | "failed" | "timed_out" | "cancelled";

/** "deterministic" is the local test provider: no network, simulated usage. */
export type ExecutionMode = "deterministic" | "live";

export interface RunSummary {
  id: string;
  agent_id: string;
  agent_name: string;
  /** What exactly ran: "Draft v4 · r12" or a published version such as "v3". */
  version_label: string;
  version: string | null;
  draft_revision: number | null;
  digest: string | null;
  channel: string;
  mode: ExecutionMode;
  model: string;
  status: RunStatus;
  started_at: string;
  duration_ms: number | null;
  input_tokens: number;
  output_tokens: number;
  tool_calls: number;
  cost: DecimalString | null;
  currency: string;
  pricing_status: PricingStatus;
}

export interface RunStep {
  id: string;
  kind: "model" | "tool";
  name: string;
  status: "ok" | "error";
  offset_ms: number;
  duration_ms: number;
  detail: string;
}

export interface RunDetail extends RunSummary {
  output: string | null;
  error: { code: string; message: string } | null;
  steps: RunStep[];
}

export interface ToolGrant {
  name: string;
  description: string;
  access: "read" | "write" | "external";
  approval: "approved" | "needs_approval";
  enabled: boolean;
}

export interface AgentDefinition {
  description: string;
  instructions: string;
  model: string;
  fallback: string | null;
  tools: ToolGrant[];
  input_schema: string;
}

export interface SavedCase {
  id: string;
  name: string;
  input: string;
}

export interface Draft {
  id: string;
  agent_id: string;
  name: string;
  team: string;
  owner: PersonRef;
  /** The version this draft publishes as, e.g. "v4". */
  draft_version: string;
  base_version: string | null;
  /** Optimistic-concurrency revision; saves send it back and get 409 when stale. */
  revision: number;
  definition: AgentDefinition;
  requires_approval: boolean;
  saved_cases: SavedCase[];
  updated_at: string;
  updated_by: string;
}

export interface Listing {
  id: string;
  agent_id: string;
  name: string;
  summary: string;
  publisher: string;
  category: string;
  version: string;
  source: AgentSource;
  installs: number;
  installed: boolean;
  verified: boolean;
  channels: ChannelRef[];
  updated_at: string;
}

export interface Publication {
  id: string;
  agent_id: string;
  agent_name: string;
  version: string;
  status: "live" | "pending_approval" | "failed";
  published_at: string;
  published_by: string;
}

export interface Channel {
  id: string;
  kind: ChannelKind;
  name: string;
  description: string;
  status: "connected" | "needs_setup" | "error";
  publications: number;
  last_published_at: string | null;
  error: string | null;
}

export interface ChannelDetail extends Channel {
  setup: { title: string; body: string; done: boolean }[];
  publications_list: Publication[];
  /** Present for the MCP channel: how clients connect to Agent OS's MCP endpoint. */
  mcp: { path: string; transport: string; auth: string; tools: string[] } | null;
}

export interface Member {
  user_id: string;
  name: string;
  email: string;
  role: Role;
  joined_at: string;
  last_active_at: string | null;
}
