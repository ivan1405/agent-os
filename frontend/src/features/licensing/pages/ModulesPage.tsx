import { Plus } from "lucide-react";
import { useState } from "react";
import { PageFrame } from "@/app/shell/PageFrame";
import { StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, FilterSelect, Select, TextInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Panel, PanelFooter, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, InlineNotice, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";
import { useTenants } from "@/features/identity/api";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useSession } from "@/lib/auth/session";
import { useCan, useCapabilitiesQuery } from "@/lib/capabilities/CapabilitiesProvider";
import { moduleName } from "@/lib/capabilities/modules";
import { MODULE_STATE_LABEL, moduleState } from "@/lib/capabilities/state";
import type { ModuleState } from "@/lib/capabilities/types";
import { formatDate, formatDateTime } from "@/lib/format";
import { useSearchState } from "@/lib/hooks/useSearchState";
import {
  GRANT_STATUS_LABEL,
  GRANT_STATUS_TONE,
  useCreateGrant,
  useGrantAction,
  useGrants,
  useLicensableModules,
  useLicensingAudit,
  usePlans,
  useTenantLicense,
  type Grant,
  type GrantAction,
  type LicensableModule,
} from "../api";

const STATE_TONE: Record<ModuleState, "ok" | "warn" | "bad" | "neutral"> = {
  available: "ok",
  unlicensed: "warn",
  forbidden: "neutral",
  unavailable: "bad",
  unknown: "neutral",
};

const toUtcEnd = (date: string) => (date ? new Date(`${date}T23:59:59Z`).toISOString() : null);
const limitsText = (limits: Record<string, string>) =>
  Object.entries(limits)
    .map(([k, v]) => `${k.replaceAll("_", " ")}: ${v}`)
    .join(" · ") || "—";

export function ModulesPage() {
  const { me } = useSession();
  const operator = Boolean(me?.user.platform_operator) && !me?.tenant;
  return (
    <PageFrame title="Modules & licenses">
      <PageHeader
        title="Modules & licenses"
        description={
          operator
            ? "Grant, suspend and revoke optional modules per organization. Core modules are always included."
            : "Which modules this organization can use. Optional modules need a licence from the platform operator."
        }
      />
      {operator ? <OperatorGrants /> : <TenantModules />}
    </PageFrame>
  );
}

function TenantModules() {
  const caps = useCapabilitiesQuery();
  const canReadLicences = useCan("licensing.tenant.read");
  return (
    <>
      <Panel aria-labelledby="module-states">
        <PanelHeader
          id="module-states"
          title="Modules"
          subtitle="For your role in this organization"
        />
        <QueryView query={caps} moduleName="Licensing" loading={<LoadingState rows={8} />}>
          {(data) => (
            <Table label="Modules">
              <thead>
                <tr>
                  <TH>Module</TH>
                  <TH>Type</TH>
                  <TH>State</TH>
                  <TH className="hidden md:table-cell">What you can do</TH>
                </tr>
              </thead>
              <tbody>
                {data.modules.map((m) => {
                  const state = moduleState(data, m.id);
                  return (
                    <TR key={m.id}>
                      <TD className="font-medium">{moduleName(m.id)}</TD>
                      <TD>{m.kind === "core" ? "Core" : "Optional"}</TD>
                      <TD>
                        <StatusPill tone={STATE_TONE[state]}>
                          {MODULE_STATE_LABEL[state]}
                        </StatusPill>
                      </TD>
                      <TD className="hidden text-fg-2 md:table-cell">
                        {state === "available"
                          ? `${m.actions.length} actions`
                          : state === "unlicensed"
                            ? "Ask your platform operator for a licence."
                            : state === "unavailable"
                              ? "Not running in this deployment."
                              : "Your role has no access."}
                      </TD>
                    </TR>
                  );
                })}
              </tbody>
            </Table>
          )}
        </QueryView>
      </Panel>
      {canReadLicences ? <TenantLicences /> : null}
    </>
  );
}

function TenantLicences() {
  const licence = useTenantLicense();
  return (
    <Panel aria-labelledby="licences">
      <PanelHeader
        id="licences"
        title="Licences"
        subtitle="Read-only · managed by the platform operator"
      />
      <QueryView
        query={licence}
        moduleName="Licensing"
        compact
        loading={<LoadingState rows={5} />}
        isEmpty={(d) => d.modules.length === 0}
        empty={<EmptyState title="No optional modules" compact />}
      >
        {(data) => (
          <Table label="Licences">
            <thead>
              <tr>
                <TH>Module</TH>
                <TH>Licence</TH>
                <TH className="hidden md:table-cell">Plan</TH>
                <TH>Valid until</TH>
                <TH className="hidden lg:table-cell">Limits</TH>
              </tr>
            </thead>
            <tbody>
              {data.modules.map((m) => (
                <TR key={m.entitlement}>
                  <TD className="font-medium">{m.name}</TD>
                  <TD>
                    <StatusPill tone={GRANT_STATUS_TONE[m.status]}>
                      {GRANT_STATUS_LABEL[m.status]}
                    </StatusPill>
                  </TD>
                  <TD className="hidden md:table-cell">{m.plan?.name ?? "—"}</TD>
                  <TD>
                    {m.status === "none"
                      ? "—"
                      : m.valid_until
                        ? formatDate(m.valid_until)
                        : "No expiry"}
                  </TD>
                  <TD className="hidden text-fg-2 lg:table-cell">{limitsText(m.limits)}</TD>
                </TR>
              ))}
            </tbody>
          </Table>
        )}
      </QueryView>
    </Panel>
  );
}

function OperatorGrants() {
  const tenants = useTenants();
  const modules = useLicensableModules();
  const [s, set] = useSearchState({ tenant: "" });
  const tenantId = s.tenant || tenants.data?.items[0]?.id || null;
  const [granting, setGranting] = useState(false);
  const moduleList = modules.data ?? [];
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <FilterSelect
          label="Organization"
          value={tenantId ?? ""}
          allLabel={null}
          defaultValue={tenantId ?? ""}
          onChange={(tenant) => set({ tenant })}
          options={(tenants.data?.items ?? []).map((t) => ({
            value: t.id,
            label: `${t.name} (${t.member_count} members)`,
          }))}
        />
        <Button
          className="ml-auto"
          variant="primary"
          icon={<Plus aria-hidden="true" />}
          disabled={!tenantId || !moduleList.length}
          onClick={() => setGranting(true)}
        >
          Grant licence
        </Button>
      </div>
      {tenants.isPending ? (
        <LoadingState rows={4} />
      ) : tenants.isError ? (
        <InlineNotice tone="bad">{errorMessage(tenants.error)}</InlineNotice>
      ) : (
        <>
          <GrantsTable tenantId={tenantId} modules={moduleList} />
          <AuditTable tenantId={tenantId} modules={moduleList} />
        </>
      )}
      {granting && tenantId ? (
        <GrantDialog tenantId={tenantId} modules={moduleList} onClose={() => setGranting(false)} />
      ) : null}
    </>
  );
}

const nameOf = (modules: LicensableModule[], entitlement: string | null) =>
  modules.find((m) => m.entitlement === entitlement)?.name ?? entitlement ?? "—";

const ACTION_COPY: Record<
  GrantAction,
  { title: string; confirm: string; body: string; done: string }
> = {
  suspend: {
    title: "Suspend",
    confirm: "Suspend licence",
    body: "Users lose access until you reactivate it. Data is kept.",
    done: "suspended",
  },
  revoke: {
    title: "Revoke",
    confirm: "Revoke licence",
    body: "Ends the licence. Data is kept; grant the module again to restore access.",
    done: "revoked",
  },
  reactivate: {
    title: "Reactivate",
    confirm: "Reactivate licence",
    body: "Restores access with the same plan and limits.",
    done: "reactivated",
  },
};

function GrantsTable({
  tenantId,
  modules,
}: {
  tenantId: string | null;
  modules: LicensableModule[];
}) {
  const grants = useGrants(tenantId);
  const plans = usePlans();
  const [pending, setPending] = useState<{ grant: Grant; action: GrantAction } | null>(null);
  const planName = (id: string | null) =>
    id ? (plans.data?.find((p) => p.id === id)?.name ?? id) : "—";
  return (
    <Panel aria-labelledby="grants">
      <PanelHeader id="grants" title="Licences" />
      <QueryView
        query={grants}
        moduleName="Licensing"
        compact
        loading={<LoadingState rows={5} />}
        isEmpty={(d) => d.items.length === 0}
        empty={
          <EmptyState title="No licences" compact>
            Only core modules are available to this organization.
          </EmptyState>
        }
      >
        {(data) => (
          <>
            <Table label="Licences">
              <thead>
                <tr>
                  <TH>Module</TH>
                  <TH>Status</TH>
                  <TH className="hidden md:table-cell">Plan</TH>
                  <TH className="hidden md:table-cell">Valid from</TH>
                  <TH>Valid until</TH>
                  <TH className="hidden lg:table-cell">Reason</TH>
                  <TH>
                    <span className="sr-only">Actions</span>
                  </TH>
                </tr>
              </thead>
              <tbody>
                {data.items.map((g) => {
                  const name = nameOf(modules, g.entitlement);
                  const actions: GrantAction[] =
                    g.status === "active"
                      ? ["suspend", "revoke"]
                      : g.status === "suspended"
                        ? ["reactivate", "revoke"]
                        : g.status === "expired" || g.status === "revoked"
                          ? ["reactivate"]
                          : [];
                  return (
                    <TR key={g.id}>
                      <TD className="font-medium">{name}</TD>
                      <TD>
                        <StatusPill tone={GRANT_STATUS_TONE[g.status]}>
                          {GRANT_STATUS_LABEL[g.status]}
                        </StatusPill>
                      </TD>
                      <TD className="hidden md:table-cell">{planName(g.plan_id)}</TD>
                      <TD className="hidden md:table-cell">
                        {g.valid_from ? formatDate(g.valid_from) : "—"}
                      </TD>
                      <TD>{g.valid_until ? formatDate(g.valid_until) : "No expiry"}</TD>
                      <TD className="hidden text-fg-2 lg:table-cell">{g.reason ?? "—"}</TD>
                      <TD align="right">
                        <span className="inline-flex gap-1">
                          {actions.map((action) => (
                            <Button
                              key={action}
                              size="sm"
                              variant={action === "revoke" ? "danger" : "secondary"}
                              onClick={() => setPending({ grant: g, action })}
                            >
                              {ACTION_COPY[action].title}
                              <span className="sr-only"> {name}</span>
                            </Button>
                          ))}
                        </span>
                      </TD>
                    </TR>
                  );
                })}
              </tbody>
            </Table>
            <PanelFooter>
              Changes take effect within a minute; running work finishes, new work is refused.
            </PanelFooter>
          </>
        )}
      </QueryView>
      {pending ? (
        <GrantActionDialog
          grant={pending.grant}
          action={pending.action}
          name={nameOf(modules, pending.grant.entitlement)}
          onClose={() => setPending(null)}
        />
      ) : null}
    </Panel>
  );
}

function GrantActionDialog({
  grant,
  action,
  name,
  onClose,
}: {
  grant: Grant;
  action: GrantAction;
  name: string;
  onClose: () => void;
}) {
  const [reason, setReason] = useState("");
  const [until, setUntil] = useState("");
  const mutate = useGrantAction();
  const toast = useToast();
  const errors = fieldErrors(mutate.error);
  const copy = ACTION_COPY[action];
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={`${copy.title} ${name}?`}
      description={copy.body}
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant={action === "revoke" ? "danger" : "primary"}
            loading={mutate.isPending}
            onClick={() =>
              mutate.mutate(
                { grantId: grant.id, action, reason: reason.trim(), validUntil: toUtcEnd(until) },
                {
                  onSuccess: () => {
                    toast.success(`${name} ${copy.done}.`);
                    onClose();
                  },
                },
              )
            }
          >
            {copy.confirm}
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        {mutate.isError && !Object.keys(errors).length ? (
          <InlineNotice tone="bad">{errorMessage(mutate.error)}</InlineNotice>
        ) : null}
        <Field label="Reason" error={errors.reason} hint="Recorded in the licence audit log.">
          {(p) => <TextInput {...p} value={reason} onChange={(e) => setReason(e.target.value)} />}
        </Field>
        {action === "reactivate" ? (
          <Field label="Valid until" error={errors.valid_until} hint="Optional. Dates are UTC.">
            {(p) => (
              <TextInput
                {...p}
                type="date"
                value={until}
                onChange={(e) => setUntil(e.target.value)}
              />
            )}
          </Field>
        ) : null}
      </div>
    </Dialog>
  );
}

function GrantDialog({
  tenantId,
  modules,
  onClose,
}: {
  tenantId: string;
  modules: LicensableModule[];
  onClose: () => void;
}) {
  const [form, setForm] = useState({ module: "", plan_id: "", valid_until: "", reason: "" });
  const plans = usePlans();
  const grant = useCreateGrant();
  const toast = useToast();
  const errors = fieldErrors(grant.error);
  const chosen = modules.find((m) => m.id === form.module);
  const matchingPlans = (plans.data ?? []).filter(
    (p) => !chosen || p.entitlements.includes(chosen.entitlement),
  );
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title="Grant licence"
      description="Gives the organization access to an optional module."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            disabled={!form.module}
            loading={grant.isPending}
            onClick={() =>
              grant.mutate(
                {
                  tenant_id: tenantId,
                  module: form.module,
                  plan_id: form.plan_id || null,
                  valid_until: toUtcEnd(form.valid_until),
                  reason: form.reason.trim() || null,
                },
                {
                  onSuccess: () => {
                    toast.success(`${chosen?.name ?? moduleName(form.module)} granted.`);
                    onClose();
                  },
                },
              )
            }
          >
            Grant
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-4">
        {grant.isError && !Object.keys(errors).length ? (
          <InlineNotice tone="bad">{errorMessage(grant.error)}</InlineNotice>
        ) : null}
        <Field label="Module" required error={errors.module}>
          {(p) => (
            <Select
              {...p}
              value={form.module}
              onChange={(e) => setForm({ ...form, module: e.target.value, plan_id: "" })}
            >
              <option value="">Choose a module</option>
              {modules.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {chosen ? <p className="-mt-2 text-xs text-fg-2">{chosen.description}</p> : null}
        <Field label="Plan" error={errors.plan_id} hint="Optional. Plans carry default limits.">
          {(p) => (
            <Select
              {...p}
              value={form.plan_id}
              onChange={(e) => setForm({ ...form, plan_id: e.target.value })}
            >
              <option value="">No plan</option>
              {matchingPlans.map((plan) => (
                <option key={plan.id} value={plan.id}>
                  {plan.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field
          label="Valid until"
          hint="Leave empty for no expiry. Dates are UTC."
          error={errors.valid_until}
        >
          {(p) => (
            <TextInput
              {...p}
              type="date"
              value={form.valid_until}
              onChange={(e) => setForm({ ...form, valid_until: e.target.value })}
            />
          )}
        </Field>
        <Field label="Reason" error={errors.reason}>
          {(p) => (
            <TextInput
              {...p}
              value={form.reason}
              onChange={(e) => setForm({ ...form, reason: e.target.value })}
            />
          )}
        </Field>
      </div>
    </Dialog>
  );
}

function AuditTable({
  tenantId,
  modules,
}: {
  tenantId: string | null;
  modules: LicensableModule[];
}) {
  const audit = useLicensingAudit(tenantId);
  return (
    <Panel aria-labelledby="licence-audit">
      <PanelHeader id="licence-audit" title="Licence history" subtitle="Latest 20 changes" />
      <QueryView
        query={audit}
        moduleName="Licensing"
        compact
        loading={<LoadingState rows={3} />}
        isEmpty={(d) => d.items.length === 0}
        empty={<EmptyState title="No changes yet" compact />}
      >
        {(data) => (
          <Table label="Licence history">
            <thead>
              <tr>
                <TH>When (UTC)</TH>
                <TH>Change</TH>
                <TH>Module</TH>
                <TH className="hidden md:table-cell">Status</TH>
                <TH className="hidden lg:table-cell">Reason</TH>
              </tr>
            </thead>
            <tbody>
              {data.items.map((a) => (
                <TR key={a.id}>
                  <TD>{formatDateTime(a.occurred_at)}</TD>
                  <TD className="code text-xs">{a.action}</TD>
                  <TD>{nameOf(modules, a.entitlement)}</TD>
                  <TD className="hidden md:table-cell">
                    {a.from_status || a.to_status
                      ? `${a.from_status ?? "—"} → ${a.to_status ?? "—"}`
                      : "—"}
                  </TD>
                  <TD className="hidden text-fg-2 lg:table-cell">{a.reason ?? "—"}</TD>
                </TR>
              ))}
            </tbody>
          </Table>
        )}
      </QueryView>
    </Panel>
  );
}
