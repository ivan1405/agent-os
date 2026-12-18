import { Check, Undo2, X } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, TextArea } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { KeyValues, Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState, InlineNotice, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { TabPanel, Tabs } from "@/components/ui/Tabs";
import { useToast } from "@/components/ui/Toast";
import { usePeopleDirectory } from "@/features/identity/api";
import { useAgentDirectory } from "@/features/registry/api";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useSession } from "@/lib/auth/session";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatDateTime, formatRelative } from "@/lib/format";
import { useCursor, useSearchState } from "@/lib/hooks/useSearchState";
import {
  ACTION_LABEL,
  STATUS,
  scopeName,
  useApprovals,
  useAudit,
  useDecide,
  usePolicies,
  useRequirements,
  useRevokeApproval,
  type Approval,
  type ApprovalStatus,
  type AuditEvent,
  type Policy,
} from "../api";

const DEFAULTS: Record<"tab" | "status", string> = { tab: "requests", status: "pending" };
const STATUSES: ApprovalStatus[] = ["pending", "approved", "rejected", "revoked"];

const AUDIT_LABEL: Record<AuditEvent["action"], string> = {
  "policy.created": "Policy created",
  "policy.updated": "Policy updated",
  "approval.requested": "Approval requested",
  "approval.approved": "Approved",
  "approval.rejected": "Rejected",
  "approval.revoked": "Revoked",
  "approval.blocked": "Use blocked",
};

type Dialogs =
  | { kind: "decide"; approval: Approval; decision: "approved" | "rejected" }
  | { kind: "revoke"; approval: Approval };

export function ApprovalsPage() {
  const [s, set] = useSearchState(DEFAULTS);
  const canPolicies = useCan("governance.policy.read");
  const canAudit = useCan("governance.audit.read");
  const canDecide = useCan("governance.approval.decide");
  const tab =
    (s.tab === "policies" && canPolicies) || (s.tab === "audit" && canAudit) ? s.tab : "requests";

  return (
    <PageFrame title="Approvals">
      <PageHeader
        title="Approvals"
        description="Each exact agent version needs approval per action and channel before it is used there."
      />
      {!canDecide ? (
        <InlineNotice>You can review requests. Only tenant admins can decide them.</InlineNotice>
      ) : null}
      <Tabs
        label="Governance"
        value={tab}
        onValueChange={(v) => set({ tab: v })}
        items={[
          { value: "requests", label: "Requests" },
          ...(canPolicies ? [{ value: "policies", label: "Policies" }] : []),
          ...(canAudit ? [{ value: "audit", label: "Audit log" }] : []),
        ]}
      >
        <TabPanel value="requests">
          <Requests
            status={
              STATUSES.includes(s.status as ApprovalStatus)
                ? (s.status as ApprovalStatus)
                : "pending"
            }
            onStatus={(status) => set({ status })}
          />
        </TabPanel>
        {canPolicies ? (
          <TabPanel value="policies">
            <Policies />
          </TabPanel>
        ) : null}
        {canAudit ? (
          <TabPanel value="audit">
            <AuditLog />
          </TabPanel>
        ) : null}
      </Tabs>
    </PageFrame>
  );
}

function Requests({
  status,
  onStatus,
}: {
  status: ApprovalStatus;
  onStatus: (status: ApprovalStatus) => void;
}) {
  const { cursor, hasPrevious, next, previous } = useCursor();
  const approvals = useApprovals(status, cursor);
  const canReadPolicies = useCan("governance.policy.read");
  const policies = usePolicies(canReadPolicies);
  const [dialog, setDialog] = useState<Dialogs | null>(null);
  const policyById = new Map((policies.data?.items ?? []).map((p) => [p.id, p]));

  return (
    <div className="flex flex-col gap-3">
      <Segmented
        label="Request status"
        value={status}
        onChange={onStatus}
        items={STATUSES.map((value) => ({ value, label: STATUS[value].label }))}
      />
      <QueryView
        query={approvals}
        moduleName="Governance"
        loading={<LoadingState label="Loading approvals" rows={4} />}
        isEmpty={(d) => d.items.length === 0}
        empty={
          <Panel>
            <EmptyState
              title={
                status === "pending"
                  ? "Nothing waiting for approval"
                  : `No ${STATUS[status].label.toLowerCase()} requests`
              }
            >
              {status === "pending"
                ? "Requests appear when a builder publishes a version or targets a new channel."
                : null}
            </EmptyState>
          </Panel>
        }
      >
        {(data) => (
          <>
            <ul className="flex flex-col gap-3" aria-label={`${STATUS[status].label} requests`}>
              {data.items.map((a) => (
                <li key={a.id}>
                  <ApprovalCard
                    approval={a}
                    policy={a.policy_id ? (policyById.get(a.policy_id) ?? null) : null}
                    onAction={setDialog}
                  />
                </li>
              ))}
            </ul>
            <Panel>
              <Pagination
                summary={`${data.items.length} on this page · newest first`}
                hasPrevious={hasPrevious}
                nextCursor={data.next_cursor}
                onPrevious={previous}
                onNext={next}
              />
            </Panel>
          </>
        )}
      </QueryView>
      {dialog?.kind === "decide" ? (
        <DecisionDialog {...dialog} onClose={() => setDialog(null)} />
      ) : dialog?.kind === "revoke" ? (
        <RevokeDialog approval={dialog.approval} onClose={() => setDialog(null)} />
      ) : null}
    </div>
  );
}

function useApprovalTitle(a: Approval): string {
  const agents = useAgentDirectory();
  return `${agents.get(a.agent_id)?.name ?? "Agent"} v${a.agent_version}`;
}

function ApprovalCard({
  approval: a,
  policy,
  onAction,
}: {
  approval: Approval;
  policy: Policy | null;
  onAction: (dialog: Dialogs) => void;
}) {
  const agents = useAgentDirectory();
  const person = usePeopleDirectory();
  const { me } = useSession();
  const canDecide = useCan("governance.approval.decide");
  const own = a.requested_by === me?.user.id;
  const ev = a.evaluation;
  const headingId = `apr-${a.id}`;
  return (
    <Panel aria-labelledby={headingId} className="p-4">
      <div className="flex flex-wrap items-start gap-3">
        <div className="min-w-0 flex-1">
          <h2 id={headingId} className="text-[15px] font-semibold">
            <Link to={`/registry/${a.agent_id}`} className="hover:underline">
              {agents.get(a.agent_id)?.name ?? "Agent"}
            </Link>{" "}
            <span className="code text-sm font-normal text-fg-2">v{a.agent_version}</span> →{" "}
            {scopeName(a.scope)}
          </h2>
          <p className="text-[12.5px] text-fg-2">
            {ACTION_LABEL[a.action]} · requested by {person(a.requested_by)}{" "}
            {formatRelative(a.requested_at)}
          </p>
        </div>
        <StatusPill tone={STATUS[a.status].tone}>{STATUS[a.status].label}</StatusPill>
      </div>
      <KeyValues
        className="mt-3"
        items={[
          {
            label: "Digest",
            value: (
              <span className="code text-xs break-all">
                {a.digest ?? "Bound when the version is published"}
              </span>
            ),
          },
          {
            label: "Evaluation",
            value: ev ? (
              <span className="inline-flex flex-wrap items-center gap-1.5">
                <StatusPill
                  tone={ev.outcome === "passed" ? "ok" : ev.outcome === "failed" ? "bad" : "warn"}
                >
                  {ev.passed}/{ev.passed + ev.failed} passed
                </StatusPill>
                <span className="text-xs text-muted">{formatRelative(ev.occurred_at)}</span>
              </span>
            ) : (
              <StatusPill tone="warn">No evaluation of this version</StatusPill>
            ),
          },
          {
            label: "Policy",
            value: a.policy_id
              ? `${policy?.name ?? "Policy"} (revision ${a.policy_revision ?? "?"})`
              : a.status === "pending"
                ? "Applied when decided"
                : "No policy applied",
          },
          ...(a.justification ? [{ label: "Justification", value: a.justification }] : []),
          ...(a.decided_by && a.decided_at
            ? [
                {
                  label: a.status === "revoked" ? "Revoked" : "Decision",
                  value: `${person(a.decided_by)}, ${formatDateTime(a.decided_at)} UTC${a.decision_note ? ` — “${a.decision_note}”` : ""}`,
                },
              ]
            : []),
        ]}
      />
      {canDecide && a.status === "pending" ? (
        own ? (
          <p className="mt-4 text-right text-xs text-muted">
            You requested this. Another admin must decide it.
          </p>
        ) : (
          <div className="mt-4 flex flex-wrap justify-end gap-2">
            <Button
              variant="danger"
              icon={<X aria-hidden="true" />}
              onClick={() => onAction({ kind: "decide", approval: a, decision: "rejected" })}
            >
              Reject
            </Button>
            <Button
              variant="primary"
              icon={<Check aria-hidden="true" />}
              onClick={() => onAction({ kind: "decide", approval: a, decision: "approved" })}
            >
              Approve
            </Button>
          </div>
        )
      ) : null}
      {canDecide && a.status === "approved" ? (
        <div className="mt-4 flex justify-end">
          <Button
            icon={<Undo2 aria-hidden="true" />}
            onClick={() => onAction({ kind: "revoke", approval: a })}
          >
            Revoke
          </Button>
        </div>
      ) : null}
    </Panel>
  );
}

function DecisionDialog({
  approval,
  decision,
  onClose,
}: {
  approval: Approval;
  decision: "approved" | "rejected";
  onClose: () => void;
}) {
  const [note, setNote] = useState("");
  const decide = useDecide();
  const toast = useToast();
  const errors = fieldErrors(decide.error);
  const approve = decision === "approved";
  const title = useApprovalTitle(approval);
  const target = scopeName(approval.scope);
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={`${approve ? "Approve" : "Reject"} ${title} for ${target}?`}
      description={
        approve
          ? "Applies to this exact version and digest only. Other versions and channels need their own approval."
          : "The builder sees your note. They can fix the issue and request approval again."
      }
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant={approve ? "primary" : "danger"}
            loading={decide.isPending}
            onClick={() =>
              decide.mutate(
                { id: approval.id, decision, note: note.trim() || null },
                {
                  onSuccess: () => {
                    toast.success(`${title} ${approve ? "approved" : "rejected"} for ${target}.`);
                    onClose();
                  },
                },
              )
            }
          >
            {approve ? "Approve" : "Reject"}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        {decide.isError && !errors.note ? (
          <InlineNotice tone="bad">{errorMessage(decide.error)}</InlineNotice>
        ) : null}
        <Field
          label="Note"
          hint={approve ? "Optional." : "Explain what must change."}
          error={errors.note}
        >
          {(p) => (
            <TextArea
              {...p}
              className="min-h-24"
              maxLength={2000}
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
          )}
        </Field>
      </div>
    </Dialog>
  );
}

function RevokeDialog({ approval, onClose }: { approval: Approval; onClose: () => void }) {
  const [note, setNote] = useState("");
  const revoke = useRevokeApproval();
  const toast = useToast();
  const title = useApprovalTitle(approval);
  const target = scopeName(approval.scope);
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={`Revoke approval of ${title} for ${target}?`}
      description="Services stop using this version there at their next decision check."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="danger"
            loading={revoke.isPending}
            onClick={() =>
              revoke.mutate(
                { id: approval.id, note: note.trim() || null },
                {
                  onSuccess: () => {
                    toast.success(`Approval revoked for ${title} on ${target}.`);
                    onClose();
                  },
                },
              )
            }
          >
            Revoke
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        {revoke.isError ? (
          <InlineNotice tone="bad">{errorMessage(revoke.error)}</InlineNotice>
        ) : null}
        <Field label="Note" hint="Optional. Recorded in the audit log.">
          {(p) => (
            <TextArea
              {...p}
              className="min-h-24"
              maxLength={2000}
              value={note}
              onChange={(e) => setNote(e.target.value)}
            />
          )}
        </Field>
      </div>
    </Dialog>
  );
}

function Policies() {
  const policies = usePolicies();
  const requirements = useRequirements();
  const required = requirements.data?.required_actions ?? [];
  return (
    <Panel aria-labelledby="policies">
      <PanelHeader
        id="policies"
        title="Policies"
        subtitle={
          requirements.data
            ? required.length
              ? `Approval required for: ${required.map((a) => ACTION_LABEL[a]).join(", ")}.`
              : "No action requires approval in this tenant."
            : undefined
        }
      />
      <QueryView
        query={policies}
        moduleName="Governance"
        compact
        loading={<LoadingState label="Loading policies" rows={4} />}
        isEmpty={(d) => d.items.length === 0}
        empty={
          <EmptyState title="No policies" compact>
            Requests are decided without extra conditions.
          </EmptyState>
        }
      >
        {(data) => (
          <Table label="Policies">
            <thead>
              <tr>
                <TH>Policy</TH>
                <TH>Action</TH>
                <TH className="hidden md:table-cell">Scope</TH>
                <TH>Needs passing evaluation</TH>
                <TH>Status</TH>
                <TH align="right" className="hidden md:table-cell">
                  Revision
                </TH>
                <TH className="hidden lg:table-cell">Updated</TH>
              </tr>
            </thead>
            <tbody>
              {data.items.map((p) => (
                <TR key={p.id}>
                  <TD className="font-medium">{p.name}</TD>
                  <TD>{ACTION_LABEL[p.action]}</TD>
                  <TD className="hidden md:table-cell">{scopeName(p.scope)}</TD>
                  <TD>{p.require_passing_evaluation ? "Yes" : "No"}</TD>
                  <TD>
                    <StatusPill tone={p.enabled ? "ok" : "neutral"}>
                      {p.enabled ? "Enabled" : "Disabled"}
                    </StatusPill>
                  </TD>
                  <TD align="right" className="num hidden md:table-cell">
                    {p.revision}
                  </TD>
                  <TD className="hidden lg:table-cell">{formatRelative(p.updated_at)}</TD>
                </TR>
              ))}
            </tbody>
          </Table>
        )}
      </QueryView>
    </Panel>
  );
}

function AuditLog() {
  const { cursor, hasPrevious, next, previous } = useCursor();
  const audit = useAudit(cursor);
  const person = usePeopleDirectory();
  const agents = useAgentDirectory();
  return (
    <Panel aria-labelledby="audit">
      <PanelHeader
        id="audit"
        title="Audit log"
        subtitle="Policy changes and approval decisions, newest first."
      />
      <QueryView
        query={audit}
        moduleName="Governance"
        compact
        loading={<LoadingState label="Loading audit log" rows={6} />}
        isEmpty={(d) => d.items.length === 0}
        empty={<EmptyState title="No audit events yet" compact />}
      >
        {(data) => (
          <>
            <Table label="Audit events">
              <thead>
                <tr>
                  <TH>When (UTC)</TH>
                  <TH>Event</TH>
                  <TH>Subject</TH>
                  <TH className="hidden md:table-cell">Actor</TH>
                </tr>
              </thead>
              <tbody>
                {data.items.map((e) => {
                  const d = e.details as Record<string, unknown>;
                  const subject =
                    e.resource_type === "policy"
                      ? String(d.name ?? "Policy")
                      : `${agents.get(String(d.agent_id))?.name ?? "Agent"} v${String(d.agent_version ?? "?")} → ${scopeName(String(d.scope ?? "general"))}`;
                  return (
                    <TR key={e.id}>
                      <TD className="num whitespace-nowrap">{formatDateTime(e.occurred_at)}</TD>
                      <TD>{AUDIT_LABEL[e.action]}</TD>
                      <TD>{subject}</TD>
                      <TD className="hidden md:table-cell">{person(e.actor)}</TD>
                    </TR>
                  );
                })}
              </tbody>
            </Table>
            <Pagination
              summary="Read-only · retained by the governance service"
              hasPrevious={hasPrevious}
              nextCursor={data.next_cursor}
              onPrevious={previous}
              onNext={next}
            />
          </>
        )}
      </QueryView>
    </Panel>
  );
}
