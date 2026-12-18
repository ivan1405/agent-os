/** AGENTOS_MOCK_LAYER — governance rules shared by the sample data and the mock handlers. */
import type { Approval, AuditEvent, GovernedAction, Policy } from "@/features/governance/api";
import type { AgentDetail } from "@/features/registry/api";
import type { TenantData } from "./seed";

/** Integer version used by the governance and evaluations contracts ("v3" → 3, else by position). */
export function versionNumber(agent: Pick<AgentDetail, "versions">, label: string): number {
  const match = /^v(\d+)$/.exec(label);
  if (match) return Number(match[1]);
  const index = agent.versions.findIndex((v) => v.version === label);
  return agent.versions.length - Math.max(index, 0);
}

export function versionLabel(agent: Pick<AgentDetail, "versions">, version: number): string {
  return (
    agent.versions.find((v) => versionNumber(agent, v.version) === version)?.version ??
    `v${version}`
  );
}

/** The most specific enabled policy for an action and scope. */
export function policyFor(
  policies: Policy[],
  action: GovernedAction,
  scope: string,
): Policy | null {
  const enabled = policies.filter((p) => p.enabled && p.action === action);
  return enabled.find((p) => p.scope === scope) ?? enabled.find((p) => p.scope === "*") ?? null;
}

export function evidenceFor(
  data: Pick<TenantData, "evalRuns">,
  agentId: string,
  version: number,
): Approval["evaluation"] {
  const run = data.evalRuns.find((e) => e.agent_id === agentId && e.agent_version === version);
  return run
    ? {
        evaluation_id: run.id,
        suite_id: run.dataset_id,
        outcome: run.outcome,
        passed: run.passed,
        failed: run.failed,
        occurred_at: run.completed_at,
      }
    : null;
}

export function recordAudit(
  data: Pick<TenantData, "audit">,
  tenantId: string,
  event: Omit<AuditEvent, "id" | "tenant_id" | "correlation_id">,
  id: string = newUuid(),
): void {
  data.audit.unshift({ id, tenant_id: tenantId, correlation_id: null, ...event });
}

export function requestApproval(
  data: TenantData,
  tenantId: string,
  input: {
    agent: AgentDetail;
    version: number;
    scope: string;
    action?: GovernedAction;
    requestedBy: string;
    justification: string | null;
  },
): Approval {
  const now = new Date().toISOString();
  const approval: Approval = {
    id: newUuid(),
    tenant_id: tenantId,
    agent_id: input.agent.id,
    agent_version: input.version,
    digest:
      input.agent.versions.find((v) => versionNumber(input.agent, v.version) === input.version)
        ?.digest ?? null,
    action: input.action ?? "agent.distribute",
    scope: input.scope,
    status: "pending",
    justification: input.justification,
    requested_by: input.requestedBy,
    requested_at: now,
    decided_by: null,
    decided_at: null,
    decision_note: null,
    policy_id: null,
    policy_revision: null,
    evaluation: evidenceFor(data, input.agent.id, input.version),
  };
  data.approvals.unshift(approval);
  recordAudit(data, tenantId, {
    occurred_at: now,
    actor: input.requestedBy,
    action: "approval.requested",
    resource_type: "approval",
    resource_id: approval.id,
    details: {
      agent_id: approval.agent_id,
      agent_version: approval.agent_version,
      scope: approval.scope,
    },
  });
  return approval;
}

export function newUuid(): string {
  if (typeof globalThis.crypto?.randomUUID === "function") return globalThis.crypto.randomUUID();
  const hex = (n: number) =>
    Array.from({ length: n }, () => Math.floor(Math.random() * 16).toString(16)).join("");
  return `${hex(8)}-${hex(4)}-4${hex(3)}-8${hex(3)}-${hex(12)}`;
}

/** Stable sha256-shaped digest of a JSON value (not a real hash; sample data only). */
export function digestOf(value: unknown, hashFn: (text: string) => number): string {
  const text = JSON.stringify(value) ?? "null";
  return `sha256:${Array.from({ length: 8 }, (_, i) => hashFn(`${i}:${text}`).toString(16).padStart(8, "0")).join("")}`;
}
