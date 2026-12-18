import { Plus } from "lucide-react";
import { useState } from "react";
import { PageFrame } from "@/app/shell/PageFrame";
import { StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog, Dialog } from "@/components/ui/Dialog";
import { Field, FilterSelect, Select, TextInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Panel, PanelFooter, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, InlineNotice, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useSession } from "@/lib/auth/session";
import { useCan, useCapabilitiesQuery } from "@/lib/capabilities/CapabilitiesProvider";
import { moduleName } from "@/lib/capabilities/modules";
import { MODULE_STATE_LABEL, moduleState } from "@/lib/capabilities/state";
import type { ModuleState } from "@/lib/capabilities/types";
import { formatDate } from "@/lib/format";
import { useSearchState } from "@/lib/hooks/useSearchState";
import { useGrant, useGrants, useLicensedTenants, useRevoke, type Grant } from "../api";

const STATE_TONE: Record<ModuleState, "ok" | "warn" | "bad" | "neutral"> = {
  available: "ok",
  unlicensed: "warn",
  forbidden: "neutral",
  unavailable: "bad",
  unknown: "neutral",
};

const DEFAULTS: Record<"tenant", string> = { tenant: "" };

export function ModulesPage() {
  const { me } = useSession();
  const operator = Boolean(me?.platform_operator) && !me?.active_tenant;
  return (
    <PageFrame title="Modules & licenses">
      <PageHeader
        title="Modules & licenses"
        description={
          operator
            ? "Grant and revoke optional modules per tenant. Core modules are always included."
            : "Which modules this tenant can use. Optional modules need a licence from the platform operator."
        }
      />
      {operator ? <OperatorGrants /> : <TenantModules />}
    </PageFrame>
  );
}

function TenantModules() {
  const caps = useCapabilitiesQuery();
  const canReadGrants = useCan("licensing.grant.read");
  const { tenantId } = useSession();
  return (
    <>
      <Panel aria-labelledby="module-states">
        <PanelHeader id="module-states" title="Modules" subtitle="For your role in this tenant" />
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
      {canReadGrants ? <GrantsTable tenantId={tenantId} readOnly /> : null}
    </>
  );
}

function GrantsTable({ tenantId, readOnly }: { tenantId: string | null; readOnly: boolean }) {
  const grants = useGrants(tenantId);
  const revoke = useRevoke();
  const toast = useToast();
  const [revoking, setRevoking] = useState<Grant | null>(null);
  return (
    <Panel aria-labelledby="grants">
      <PanelHeader
        id="grants"
        title="Licences"
        subtitle={readOnly ? "Read-only · managed by the platform operator" : undefined}
      />
      <QueryView
        query={grants}
        moduleName="Licensing"
        compact
        loading={<LoadingState rows={5} />}
        isEmpty={(d) => d.items.length === 0}
        empty={
          <EmptyState title="No licences" compact>
            Only core modules are available.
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
                  <TH className="hidden md:table-cell">Starts</TH>
                  <TH>Expires</TH>
                  <TH className="hidden md:table-cell">Granted by</TH>
                  {!readOnly ? <TH className="sr-only">Actions</TH> : null}
                </tr>
              </thead>
              <tbody>
                {data.items.map((g) => (
                  <TR key={g.id}>
                    <TD className="font-medium">{moduleName(g.module_id)}</TD>
                    <TD>
                      <StatusPill
                        tone={
                          g.status === "active" ? "ok" : g.status === "expired" ? "warn" : "neutral"
                        }
                      >
                        {g.status === "active"
                          ? "Active"
                          : g.status === "expired"
                            ? "Expired"
                            : "Revoked"}
                      </StatusPill>
                    </TD>
                    <TD className="hidden md:table-cell">{formatDate(g.starts_at)}</TD>
                    <TD>{g.expires_at ? formatDate(g.expires_at) : "No expiry"}</TD>
                    <TD className="hidden md:table-cell">{g.granted_by}</TD>
                    {!readOnly ? (
                      <TD align="right">
                        {g.status === "active" ? (
                          <Button size="sm" variant="danger" onClick={() => setRevoking(g)}>
                            Revoke<span className="sr-only"> {moduleName(g.module_id)}</span>
                          </Button>
                        ) : null}
                      </TD>
                    ) : null}
                  </TR>
                ))}
              </tbody>
            </Table>
            <PanelFooter>
              Revoking takes effect within a minute; running work finishes, new work is refused.
            </PanelFooter>
          </>
        )}
      </QueryView>
      <ConfirmDialog
        open={revoking !== null}
        onOpenChange={(open) => !open && setRevoking(null)}
        title={`Revoke ${revoking ? moduleName(revoking.module_id) : ""}?`}
        description="Users in this tenant lose access to the module. Data is kept and returns if you grant it again."
        confirmLabel="Revoke licence"
        danger
        busy={revoke.isPending}
        onConfirm={() =>
          revoking &&
          revoke.mutate(revoking.id, {
            onSuccess: () => {
              toast.success(`${moduleName(revoking.module_id)} revoked.`);
              setRevoking(null);
            },
            onError: (e) => toast.error(errorMessage(e)),
          })
        }
      />
    </Panel>
  );
}

function OperatorGrants() {
  const tenants = useLicensedTenants(true);
  const [s, set] = useSearchState(DEFAULTS);
  const tenantId = s.tenant || tenants.data?.items[0]?.id || null;
  const [granting, setGranting] = useState(false);
  return (
    <>
      <div className="flex flex-wrap items-center gap-2">
        <FilterSelect
          label="Tenant"
          value={tenantId ?? ""}
          allLabel={null}
          defaultValue={tenantId ?? ""}
          onChange={(tenant) => set({ tenant })}
          options={(tenants.data?.items ?? []).map((t) => ({
            value: t.id,
            label: `${t.name} (${t.active_grants} active)`,
          }))}
        />
        <Button
          className="ml-auto"
          variant="primary"
          icon={<Plus aria-hidden="true" />}
          disabled={!tenantId}
          onClick={() => setGranting(true)}
        >
          Grant licence
        </Button>
      </div>
      {tenants.isPending ? (
        <LoadingState rows={4} />
      ) : (
        <GrantsTable tenantId={tenantId} readOnly={false} />
      )}
      {granting && tenantId ? (
        <GrantDialog tenantId={tenantId} onClose={() => setGranting(false)} />
      ) : null}
    </>
  );
}

const OPTIONAL = [
  "marketplace",
  "studio",
  "runtime",
  "model-gateway",
  "distribution",
  "ingestion",
  "observability",
  "finops",
  "evaluations",
  "governance",
];

function GrantDialog({ tenantId, onClose }: { tenantId: string; onClose: () => void }) {
  const [moduleId, setModuleId] = useState("");
  const [expires, setExpires] = useState("");
  const grant = useGrant();
  const toast = useToast();
  const errors = fieldErrors(grant.error);
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title="Grant licence"
      description="Replaces any active licence for the same module."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            disabled={!moduleId}
            loading={grant.isPending}
            onClick={() =>
              grant.mutate(
                {
                  tenant_id: tenantId,
                  module_id: moduleId,
                  expires_at: expires ? new Date(`${expires}T23:59:59Z`).toISOString() : null,
                },
                {
                  onSuccess: () => {
                    toast.success(`${moduleName(moduleId)} granted.`);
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
        <Field label="Module" required>
          {(p) => (
            <Select {...p} value={moduleId} onChange={(e) => setModuleId(e.target.value)}>
              <option value="">Choose a module</option>
              {OPTIONAL.map((id) => (
                <option key={id} value={id}>
                  {moduleName(id)}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field
          label="Expires on"
          hint="Leave empty for no expiry. Dates are UTC."
          error={errors.expires_at}
        >
          {(p) => (
            <TextInput
              {...p}
              type="date"
              value={expires}
              onChange={(e) => setExpires(e.target.value)}
            />
          )}
        </Field>
      </div>
    </Dialog>
  );
}
