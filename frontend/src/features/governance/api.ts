/** Governance API, typed from contracts/http/governance/v1/openapi.yaml. */
import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { api, idempotencyKey } from "@/lib/api/client";
import type { governance } from "@/lib/api/generated";
import { useTenantKey } from "@/lib/api/queryKeys";

type Schemas = governance.components["schemas"];
export type Approval = Schemas["Approval"];
export type ApprovalPage = Schemas["ApprovalPage"];
export type ApprovalStatus = Schemas["ApprovalStatus"];
export type ApprovalInput = Schemas["ApprovalInput"];
export type GovernedAction = Schemas["GovernedAction"];
export type Policy = Schemas["Policy"];
export type PolicyInput = Schemas["PolicyInput"];
export type PolicyPage = Schemas["PolicyPage"];
export type Requirements = Schemas["Requirements"];
export type AuditEvent = Schemas["AuditEvent"];
export type AuditPage = Schemas["AuditPage"];

export const ACTION_LABEL: Record<GovernedAction, string> = {
  "agent.execute": "Run",
  "agent.distribute": "Publish to a channel",
  "agent.list": "List in Marketplace",
};

export const STATUS: Record<
  ApprovalStatus,
  { label: string; tone: "ok" | "bad" | "warn" | "neutral" }
> = {
  pending: { label: "Pending", tone: "warn" },
  approved: { label: "Approved", tone: "ok" },
  rejected: { label: "Rejected", tone: "bad" },
  revoked: { label: "Revoked", tone: "neutral" },
};

const SCOPE_NAMES: Record<string, string> = {
  general: "All channels",
  "*": "Every scope",
  mcp: "MCP",
  copilot: "Copilot",
  chatgpt: "ChatGPT",
  claude: "Claude",
  teams: "Teams",
  slack: "Slack",
  custom: "Custom endpoint",
};

export function scopeName(scope: string): string {
  return SCOPE_NAMES[scope] ?? scope;
}

export function useApprovals(status: ApprovalStatus, cursor: string | null, limit = 10) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("governance", "approvals", status, cursor, limit),
    queryFn: ({ signal }) =>
      api<ApprovalPage>("/api/v1/governance/approvals", {
        query: { status, cursor, limit },
        signal,
      }),
    placeholderData: keepPreviousData,
  });
}

export function useDecide() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, ...body }: { id: string } & Schemas["DecisionInput"]) =>
      api<Approval>(`/api/v1/governance/approvals/${encodeURIComponent(id)}/decision`, {
        method: "POST",
        body,
      }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: key("governance") });
      void client.invalidateQueries({ queryKey: key("registry") });
      void client.invalidateQueries({ queryKey: key("distribution") });
    },
  });
}

export function useRequestApproval() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: ApprovalInput) =>
      api<Approval>("/api/v1/governance/approvals", {
        method: "POST",
        body,
        headers: { "Idempotency-Key": idempotencyKey() },
      }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("governance") }),
  });
}

export function useCreatePolicy() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: (body: PolicyInput) =>
      api<Policy>("/api/v1/governance/policies", { method: "POST", body }),
    onSuccess: () => client.invalidateQueries({ queryKey: key("governance") }),
  });
}

export function useRevokeApproval() {
  const key = useTenantKey();
  const client = useQueryClient();
  return useMutation({
    mutationFn: ({ id, note }: { id: string; note: string | null }) =>
      api<Approval>(`/api/v1/governance/approvals/${encodeURIComponent(id)}/revocation`, {
        method: "POST",
        body: { note },
      }),
    onSuccess: () => {
      void client.invalidateQueries({ queryKey: key("governance") });
      void client.invalidateQueries({ queryKey: key("distribution") });
    },
  });
}

export function usePolicies(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("governance", "policies"),
    queryFn: ({ signal }) =>
      api<PolicyPage>("/api/v1/governance/policies", { query: { limit: 100 }, signal }),
    enabled,
  });
}

export function useRequirements(enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("governance", "requirements"),
    queryFn: ({ signal }) => api<Requirements>("/api/v1/governance/requirements", { signal }),
    enabled,
  });
}

export function useAudit(cursor: string | null, enabled = true) {
  const key = useTenantKey();
  return useQuery({
    queryKey: key("governance", "audit", cursor),
    queryFn: ({ signal }) =>
      api<AuditPage>("/api/v1/governance/audit", { query: { cursor, limit: 20 }, signal }),
    placeholderData: keepPreviousData,
    enabled,
  });
}
