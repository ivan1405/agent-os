/** AGENTOS_MOCK_LAYER — contracts/http/governance/v1/openapi.yaml. */
import { http, HttpResponse } from "msw";
import type { ApprovalInput, Policy, PolicyInput } from "@/features/governance/api";
import {
  evidenceFor,
  newUuid,
  policyFor,
  recordAudit,
  requestApproval,
  versionLabel,
  versionNumber,
} from "../data/governance";
import { API, errorResponse, guard, paginate } from "../http";

export const governanceHandlers = [
  http.get(`${API}/governance/requirements`, async () => {
    const ctx = await guard("governance.policy.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json(ctx.data.requirements);
  }),
  http.get(`${API}/governance/policies`, async ({ request }) => {
    const ctx = await guard("governance.policy.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json(paginate(ctx.data.policies, new URL(request.url), 50));
  }),
  http.post(`${API}/governance/policies`, async ({ request }) => {
    const ctx = await guard("governance.policy.write");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as Partial<PolicyInput>;
    const name = body.name?.trim();
    if (!name || !body.action)
      return errorResponse(422, "validation_failed", "Name the policy and choose an action.", [
        { field: name ? "action" : "name", issue: "Required." },
      ]);
    const scope = body.scope ?? "*";
    if (ctx.data.policies.some((p) => p.action === body.action && p.scope === scope))
      return errorResponse(409, "conflict", "A policy for this action and scope already exists.");
    const at = new Date().toISOString();
    const policy: Policy = {
      id: newUuid(),
      tenant_id: ctx.tenantId,
      name,
      action: body.action,
      scope,
      require_passing_evaluation: body.require_passing_evaluation ?? false,
      evaluation_suite_id: body.evaluation_suite_id ?? null,
      enabled: body.enabled ?? true,
      revision: 1,
      created_by: ctx.userId,
      created_at: at,
      updated_at: at,
    };
    ctx.data.policies.push(policy);
    recordAudit(ctx.data, ctx.tenantId, {
      occurred_at: at,
      actor: ctx.userId,
      action: "policy.created",
      resource_type: "policy",
      resource_id: policy.id,
      details: { action: policy.action, scope },
    });
    return HttpResponse.json(policy, { status: 201 });
  }),
  http.get(`${API}/governance/approvals`, async ({ request }) => {
    const ctx = await guard("governance.approval.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const q = (name: string) => url.searchParams.get(name);
    const items = ctx.data.approvals.filter(
      (a) =>
        (!q("status") || a.status === q("status")) &&
        (!q("agent_id") || a.agent_id === q("agent_id")) &&
        (!q("agent_version") || a.agent_version === Number(q("agent_version"))) &&
        (!q("action") || a.action === q("action")),
    );
    return HttpResponse.json(paginate(items, url, 50));
  }),
  http.get(`${API}/governance/approvals/:id`, async ({ params }) => {
    const ctx = await guard("governance.approval.read");
    if (ctx instanceof Response) return ctx;
    const approval = ctx.data.approvals.find((a) => a.id === params.id);
    return approval
      ? HttpResponse.json(approval)
      : errorResponse(404, "not_found", "Approval request not found.");
  }),
  http.post(`${API}/governance/approvals`, async ({ request }) => {
    const ctx = await guard("governance.approval.request");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as Partial<ApprovalInput>;
    const agent = ctx.data.agents.find((a) => a.id === body.agent_id);
    if (!agent || !body.agent_version || !body.action)
      return errorResponse(422, "validation_failed", "Choose an agent, version and action.", [
        { field: agent ? "agent_version" : "agent_id", issue: "Required." },
      ]);
    const scope = body.scope ?? "general";
    const open = ctx.data.approvals.some(
      (a) =>
        a.agent_id === agent.id &&
        a.agent_version === body.agent_version &&
        a.action === body.action &&
        a.scope === scope &&
        (a.status === "pending" || a.status === "approved"),
    );
    if (open)
      return errorResponse(409, "conflict", "A request for this version and scope already exists.");
    const approval = requestApproval(ctx.data, ctx.tenantId, {
      agent,
      version: body.agent_version,
      scope,
      action: body.action,
      requestedBy: ctx.userId,
      justification: body.justification ?? null,
    });
    return HttpResponse.json(approval, { status: 201 });
  }),
  http.post(`${API}/governance/approvals/:id/decision`, async ({ params, request }) => {
    const ctx = await guard("governance.approval.decide");
    if (ctx instanceof Response) return ctx;
    const approval = ctx.data.approvals.find((a) => a.id === params.id);
    if (!approval) return errorResponse(404, "not_found", "Approval request not found.");
    if (approval.requested_by === ctx.userId)
      return errorResponse(403, "forbidden", "Someone else must decide your own request.");
    if (approval.status !== "pending")
      return errorResponse(409, "conflict", "This request was already decided.");
    const body = (await request.json()) as { decision?: string; note?: string | null };
    if (body.decision !== "approved" && body.decision !== "rejected")
      return errorResponse(422, "validation_failed", "Choose approve or reject.", [
        { field: "decision", issue: "Must be approved or rejected." },
      ]);
    const agent = ctx.data.agents.find((a) => a.id === approval.agent_id);
    const policy = policyFor(ctx.data.policies, approval.action, approval.scope);
    if (body.decision === "approved") {
      const published = agent?.versions.some(
        (v) => versionNumber(agent, v.version) === approval.agent_version,
      );
      if (!published)
        return errorResponse(412, "precondition_failed", "This version is not published yet.", [
          { field: "agent_version", issue: "version_not_published" },
        ]);
      if (policy?.require_passing_evaluation) {
        const evidence = evidenceFor(ctx.data, approval.agent_id, approval.agent_version);
        if (!evidence || evidence.outcome !== "passed")
          return errorResponse(
            412,
            "precondition_failed",
            evidence
              ? `Policy “${policy.name}” needs a passing evaluation; the latest run of this version failed.`
              : `Policy “${policy.name}” needs a passing evaluation of this version first.`,
            [{ field: "evaluation", issue: evidence ? "evaluation_failed" : "evaluation_missing" }],
          );
      }
    }
    const now = new Date().toISOString();
    approval.status = body.decision;
    approval.decided_by = ctx.userId;
    approval.decided_at = now;
    approval.decision_note = body.note?.trim() || null;
    approval.policy_id = policy?.id ?? null;
    approval.policy_revision = policy?.revision ?? null;
    approval.evaluation = evidenceFor(ctx.data, approval.agent_id, approval.agent_version);
    recordAudit(ctx.data, ctx.tenantId, {
      occurred_at: now,
      actor: ctx.userId,
      action: body.decision === "approved" ? "approval.approved" : "approval.rejected",
      resource_type: "approval",
      resource_id: approval.id,
      details: {
        agent_id: approval.agent_id,
        agent_version: approval.agent_version,
        scope: approval.scope,
      },
    });
    const channel = ctx.data.channels.find((c) => c.id === approval.scope);
    if (agent && body.decision === "approved") {
      const label = versionLabel(agent, approval.agent_version);
      const me = ctx.data.members.find((m) => m.user_id === ctx.userId);
      agent.status = "approved";
      if (channel) {
        const ref = { id: channel.id, kind: channel.kind, name: channel.name };
        if (!agent.approvals.some((a) => a.channel.id === channel.id && a.version === label))
          agent.approvals.push({
            channel: ref,
            version: label,
            approved_at: now,
            approved_by: me?.name ?? "You",
          });
        if (!agent.channels.some((c) => c.id === channel.id)) agent.channels.push(ref);
        const pending = channel.publications_list.find(
          (p) => p.agent_id === agent.id && p.status === "pending_approval",
        );
        if (pending) pending.status = "live";
      }
    }
    return HttpResponse.json(approval);
  }),
  http.post(`${API}/governance/approvals/:id/revocation`, async ({ params, request }) => {
    const ctx = await guard("governance.approval.decide");
    if (ctx instanceof Response) return ctx;
    const approval = ctx.data.approvals.find((a) => a.id === params.id);
    if (!approval) return errorResponse(404, "not_found", "Approval request not found.");
    if (approval.status !== "approved")
      return errorResponse(409, "conflict", "Only approved requests can be revoked.");
    const body = (await request.json().catch(() => ({}))) as { note?: string | null };
    const now = new Date().toISOString();
    approval.status = "revoked";
    approval.decision_note = body.note?.trim() || approval.decision_note;
    recordAudit(ctx.data, ctx.tenantId, {
      occurred_at: now,
      actor: ctx.userId,
      action: "approval.revoked",
      resource_type: "approval",
      resource_id: approval.id,
      details: {
        agent_id: approval.agent_id,
        agent_version: approval.agent_version,
        scope: approval.scope,
      },
    });
    const agent = ctx.data.agents.find((a) => a.id === approval.agent_id);
    if (agent) {
      const label = versionLabel(agent, approval.agent_version);
      agent.approvals = agent.approvals.filter(
        (a) => !(a.channel.id === approval.scope && a.version === label),
      );
    }
    return HttpResponse.json(approval);
  }),
  http.get(`${API}/governance/audit`, async ({ request }) => {
    const ctx = await guard("governance.audit.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const resource = url.searchParams.get("resource_id");
    const items = ctx.data.audit.filter((e) => !resource || e.resource_id === resource);
    return HttpResponse.json(paginate(items, url, 50));
  }),
];
