import { Pencil } from "lucide-react";
import { useState, type FormEvent } from "react";
import { PageFrame } from "@/app/shell/PageFrame";
import { PricingBadge } from "@/components/domain/Cost";
import { StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Select, TextInput } from "@/components/ui/Form";
import { FreshnessLine } from "@/components/ui/Freshness";
import { PageHeader } from "@/components/ui/PageHeader";
import { Panel, PanelFooter } from "@/components/ui/Panel";
import { ProgressBar } from "@/components/ui/Progress";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, InlineNotice } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { TabPanel, Tabs } from "@/components/ui/Tabs";
import { useToast } from "@/components/ui/Toast";
import { UnsavedChangesDialog } from "@/components/ui/UnsavedChangesDialog";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatDate, formatMoney, formatPercent } from "@/lib/format";
import { useSearchState } from "@/lib/hooks/useSearchState";
import { useUnsavedChanges } from "@/lib/hooks/useUnsavedChanges";
import { useBudgets, useRates, useUpdateBudget, type Budget } from "../api";

const DEFAULTS: Record<"tab", string> = { tab: "budgets" };

export function BudgetsPage() {
  const [s, set] = useSearchState(DEFAULTS);
  return (
    <PageFrame title="Budgets & rates">
      <PageHeader
        title="Budgets & rates"
        description="Monthly spending guardrails and the rate table used to estimate cost."
      />
      <Tabs
        label="Budgets and rates"
        value={s.tab}
        onValueChange={(tab) => set({ tab })}
        items={[
          { value: "budgets", label: "Budgets" },
          { value: "rates", label: "Rate table" },
        ]}
      >
        <TabPanel value="budgets">
          <BudgetsTab />
        </TabPanel>
        <TabPanel value="rates">
          <RatesTab />
        </TabPanel>
      </Tabs>
    </PageFrame>
  );
}

function BudgetsTab() {
  const budgets = useBudgets();
  const canWrite = useCan("finops.budget.write");
  const [editing, setEditing] = useState<Budget | null>(null);
  return (
    <div className="flex flex-col gap-3">
      <Panel>
        <QueryView
          query={budgets}
          moduleName="FinOps"
          isEmpty={(d) => d.items.length === 0}
          empty={
            <EmptyState title="No budgets yet">
              Budgets are created per team by the FinOps service.
            </EmptyState>
          }
        >
          {(data) => (
            <>
              <Table label="Budgets">
                <thead>
                  <tr>
                    <TH>Budget</TH>
                    <TH align="right">Spent / limit</TH>
                    <TH className="w-48">Used</TH>
                    <TH className="hidden md:table-cell">Warn at</TH>
                    <TH className="hidden md:table-cell">Enforcement</TH>
                    <TH className="hidden lg:table-cell">Resets</TH>
                    {canWrite ? <TH className="sr-only">Actions</TH> : null}
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((b) => {
                    const ratio = Number(b.spent) / Number(b.limit);
                    return (
                      <TR key={b.id}>
                        <TD>
                          <span className="font-medium">{b.name}</span>
                          <span className="block text-xs text-muted">
                            {b.scope.type === "team"
                              ? "Team"
                              : b.scope.type === "agent"
                                ? "Agent"
                                : "Tenant"}{" "}
                            · monthly
                            {b.note ? ` · ${b.note}` : ""}
                          </span>
                        </TD>
                        <TD align="right" className="num whitespace-nowrap">
                          {formatMoney(b.spent, b.currency)} / {formatMoney(b.limit, b.currency)}
                        </TD>
                        <TD>
                          <div className="flex items-center gap-2">
                            <ProgressBar
                              value={Number(b.spent)}
                              max={Number(b.limit)}
                              label={`${b.name} budget used`}
                              hot={ratio >= Number(b.warn_at)}
                              className="flex-1"
                            />
                            <span className="num w-12 text-right text-xs text-fg-2">
                              {formatPercent(ratio, 0)}
                            </span>
                          </div>
                        </TD>
                        <TD className="hidden md:table-cell">{formatPercent(b.warn_at, 0)}</TD>
                        <TD className="hidden md:table-cell">
                          <StatusPill tone={b.enforcement === "block" ? "warn" : "neutral"}>
                            {b.enforcement === "block" ? "Blocks new runs" : "Advisory"}
                          </StatusPill>
                        </TD>
                        <TD className="hidden lg:table-cell">{formatDate(b.resets_at)}</TD>
                        {canWrite ? (
                          <TD align="right">
                            <Button
                              size="sm"
                              variant="ghost"
                              icon={<Pencil aria-hidden="true" />}
                              onClick={() => setEditing(b)}
                            >
                              Edit<span className="sr-only"> {b.name} budget</span>
                            </Button>
                          </TD>
                        ) : null}
                      </TR>
                    );
                  })}
                </tbody>
              </Table>
              <PanelFooter>
                Spend is estimated from usage records in {data.items[0]?.currency ?? "USD"}; not an
                invoice.
                <FreshnessLine freshness={data.freshness} className="ml-auto" />
              </PanelFooter>
            </>
          )}
        </QueryView>
      </Panel>
      {editing ? <EditBudgetDialog budget={editing} onClose={() => setEditing(null)} /> : null}
    </div>
  );
}

function EditBudgetDialog({ budget, onClose }: { budget: Budget; onClose: () => void }) {
  const initial = {
    limit: budget.limit,
    warn: String(Math.round(Number(budget.warn_at) * 100)),
    enforcement: budget.enforcement,
  };
  const [form, setForm] = useState(initial);
  const update = useUpdateBudget();
  const toast = useToast();
  const errors = fieldErrors(update.error);
  const dirty = JSON.stringify(form) !== JSON.stringify(initial) && !update.isSuccess;
  const blocker = useUnsavedChanges(dirty);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    update.mutate(
      {
        id: budget.id,
        limit: form.limit.trim(),
        warn_at: (Number(form.warn) / 100).toFixed(2),
        enforcement: form.enforcement,
      },
      {
        onSuccess: (b) => {
          toast.success(`${b.name} budget updated.`);
          onClose();
        },
      },
    );
  };
  return (
    <>
      <Dialog
        open
        onOpenChange={(open) => !open && onClose()}
        title={`Edit ${budget.name} budget`}
        description="Changes apply from now; spend so far this month is kept."
        footer={
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" form="edit-budget" variant="primary" loading={update.isPending}>
              Save budget
            </Button>
          </>
        }
      >
        <form id="edit-budget" className="flex flex-col gap-4" onSubmit={submit} noValidate>
          {update.isError && !Object.keys(errors).length ? (
            <InlineNotice tone="bad">{errorMessage(update.error)}</InlineNotice>
          ) : null}
          <Field label={`Monthly limit (${budget.currency})`} error={errors.limit} required>
            {(p) => (
              <TextInput
                {...p}
                inputMode="decimal"
                className="num"
                value={form.limit}
                onChange={(e) => setForm({ ...form, limit: e.target.value })}
              />
            )}
          </Field>
          <Field label="Warn at (% of limit)" error={errors.warn_at}>
            {(p) => (
              <TextInput
                {...p}
                inputMode="numeric"
                className="num"
                value={form.warn}
                onChange={(e) => setForm({ ...form, warn: e.target.value })}
              />
            )}
          </Field>
          <Field
            label="Enforcement"
            hint="Blocking stops new native runs for this scope when the limit is reached."
          >
            {(p) => (
              <Select
                {...p}
                value={form.enforcement}
                onChange={(e) =>
                  setForm({ ...form, enforcement: e.target.value as Budget["enforcement"] })
                }
              >
                <option value="advisory">Advisory (warn only)</option>
                <option value="block">Block new runs</option>
              </Select>
            )}
          </Field>
        </form>
      </Dialog>
      <UnsavedChangesDialog blocker={blocker} />
    </>
  );
}

function RatesTab() {
  const rates = useRates();
  const fmt = (v: string | null) =>
    v === null ? <span className="text-muted">—</span> : <span className="num">${v}</span>;
  return (
    <Panel>
      <QueryView
        query={rates}
        moduleName="FinOps"
        isEmpty={(d) => d.items.length === 0}
        empty={<EmptyState title="No rates" />}
      >
        {(data) => (
          <>
            <Table label="Rate table">
              <thead>
                <tr>
                  <TH>Model</TH>
                  <TH className="hidden md:table-cell">Provider</TH>
                  <TH align="right">Input</TH>
                  <TH align="right" className="hidden lg:table-cell">
                    Cache read
                  </TH>
                  <TH align="right" className="hidden lg:table-cell">
                    Cache write
                  </TH>
                  <TH align="right">Output</TH>
                  <TH>Version</TH>
                  <TH className="hidden md:table-cell">Effective</TH>
                </tr>
              </thead>
              <tbody>
                {data.items.map((r) => (
                  <TR key={r.id}>
                    <TD className="code text-[12.5px]">{r.model}</TD>
                    <TD className="hidden md:table-cell">{r.provider}</TD>
                    <TD align="right">{fmt(r.input_per_mtok)}</TD>
                    <TD align="right" className="hidden lg:table-cell">
                      {fmt(r.cache_read_per_mtok)}
                    </TD>
                    <TD align="right" className="hidden lg:table-cell">
                      {fmt(r.cache_write_per_mtok)}
                    </TD>
                    <TD align="right">{fmt(r.output_per_mtok)}</TD>
                    <TD>
                      <PricingBadge status={r.pricing_status} rateVersion={r.version} />
                    </TD>
                    <TD className="hidden md:table-cell">{r.effective_from}</TD>
                  </TR>
                ))}
              </tbody>
            </Table>
            <PanelFooter>
              USD per million tokens. Changing a rate creates a new version; past estimates keep the
              version they used.
            </PanelFooter>
          </>
        )}
      </QueryView>
    </Panel>
  );
}
