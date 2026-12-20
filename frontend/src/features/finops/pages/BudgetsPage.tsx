import { Pencil, Plus, RefreshCw } from "lucide-react";
import { useState, type FormEvent } from "react";
import { PageFrame } from "@/app/shell/PageFrame";
import { StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Select, TextInput } from "@/components/ui/Form";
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
import { formatCount, formatDate, formatMoney } from "@/lib/format";
import { useSearchState } from "@/lib/hooks/useSearchState";
import { useUnsavedChanges } from "@/lib/hooks/useUnsavedChanges";
import { useAgentNames } from "@/features/registry/api";
import {
  RATE_CATEGORIES,
  SOURCE_LABEL,
  SOURCES,
  useBudgets,
  useCreateBudget,
  useCreatePriceVersion,
  usePriceVersions,
  useRunRepricing,
  useUpdateBudget,
  type Budget,
  type BudgetScope,
  type RateCategory,
  type UsageSource,
} from "../api";

const DEFAULTS: Record<"tab", string> = { tab: "budgets" };

const SCOPE_LABEL: Record<BudgetScope, string> = {
  tenant: "Whole organization",
  team: "Team",
  agent: "Agent",
  model: "Model",
  source: "Source",
};

const DECIMAL = /^[0-9]{1,12}(\.[0-9]{1,12})?$/;

/** "50, 80, 100" → [50, 80, 100]; anything unparseable is left for the server to reject. */
function parseThresholds(text: string): number[] {
  return text
    .split(/[\s,]+/)
    .filter(Boolean)
    .map((x) => Number(x.replace("%", "")));
}

export function BudgetsPage() {
  const [s, set] = useSearchState(DEFAULTS);
  return (
    <PageFrame title="Budgets & rates">
      <PageHeader
        title="Budgets & rates"
        description="Monthly spending guardrails and the price versions used to estimate cost."
      />
      <Tabs
        label="Budgets and rates"
        value={s.tab}
        onValueChange={(tab) => set({ tab })}
        items={[
          { value: "budgets", label: "Budgets" },
          { value: "rates", label: "Price versions" },
        ]}
      >
        <TabPanel value="budgets">
          <BudgetsTab />
        </TabPanel>
        <TabPanel value="rates">
          <PriceVersionsTab />
        </TabPanel>
      </Tabs>
    </PageFrame>
  );
}

function BudgetsTab() {
  const budgets = useBudgets();
  const canWrite = useCan("finops.budget.write");
  const names = useAgentNames(useCan("registry.agents.read"));
  const [editing, setEditing] = useState<Budget | "new" | null>(null);
  const scopeText = (b: Budget) =>
    b.scope === "tenant"
      ? SCOPE_LABEL.tenant
      : `${SCOPE_LABEL[b.scope]}: ${
          b.scope === "agent"
            ? (names.data?.get(b.scope_value ?? "") ?? "Unknown agent")
            : b.scope === "source"
              ? (SOURCE_LABEL[b.scope_value as UsageSource] ?? b.scope_value)
              : b.scope_value
        }`;
  return (
    <div className="flex flex-col gap-3">
      {canWrite ? (
        <div className="flex justify-end">
          <Button
            variant="primary"
            icon={<Plus aria-hidden="true" />}
            onClick={() => setEditing("new")}
          >
            New budget
          </Button>
        </div>
      ) : null}
      <Panel>
        <QueryView
          query={budgets}
          moduleName="FinOps"
          isEmpty={(d) => d.items.length === 0}
          empty={
            <EmptyState title="No budgets yet">
              {canWrite
                ? "Create a monthly budget for the organization, a team, an agent, a model or a source."
                : "An admin can create monthly budgets."}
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
                    {canWrite ? <TH className="sr-only">Actions</TH> : null}
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((b) => {
                    const used = Number(b.current.utilization_percent);
                    return (
                      <TR key={b.id}>
                        <TD>
                          <span className="font-medium">{b.name}</span>
                          <span className="block text-xs text-muted">
                            {scopeText(b)} · monthly
                            {b.status === "archived" ? " · archived" : ""}
                          </span>
                        </TD>
                        <TD align="right" className="num whitespace-nowrap">
                          {formatMoney(b.current.spend, b.currency)} /{" "}
                          {formatMoney(b.monthly_limit, b.currency)}
                        </TD>
                        <TD>
                          <div className="flex items-center gap-2">
                            <ProgressBar
                              value={Number(b.current.spend)}
                              max={Number(b.monthly_limit)}
                              label={`${b.name} budget used`}
                              hot={b.current.crossed_thresholds.some((x) => x >= 80)}
                              className="flex-1"
                            />
                            <span className="num w-12 text-right text-xs text-fg-2">
                              {Math.round(used)}%
                            </span>
                          </div>
                          {b.current.missing_rate_records ? (
                            <span className="mt-1 block text-xs text-muted">
                              {formatCount(b.current.missing_rate_records)} unpriced records not
                              counted
                            </span>
                          ) : null}
                        </TD>
                        <TD className="num hidden md:table-cell">
                          {b.thresholds.map((x) => `${x}%`).join(" · ")}
                        </TD>
                        <TD className="hidden md:table-cell">
                          <StatusPill tone="neutral">Advisory</StatusPill>
                        </TD>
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
                Spend for {data.month} is estimated from usage in {data.items[0]?.currency ?? "USD"}
                ; not an invoice. Budgets warn; they don't stop runs.
              </PanelFooter>
            </>
          )}
        </QueryView>
      </Panel>
      {editing ? (
        <BudgetDialog
          budget={editing === "new" ? null : editing}
          agents={names.data}
          onClose={() => setEditing(null)}
        />
      ) : null}
    </div>
  );
}

function BudgetDialog({
  budget,
  agents,
  onClose,
}: {
  budget: Budget | null;
  agents: Map<string, string> | undefined;
  onClose: () => void;
}) {
  const initial = {
    name: budget?.name ?? "",
    scope: (budget?.scope ?? "team") as BudgetScope,
    scopeValue: budget?.scope_value ?? "",
    limit: budget?.monthly_limit ?? "",
    thresholds: (budget?.thresholds ?? [50, 80, 100]).join(", "),
    status: budget?.status ?? "active",
  };
  const [form, setForm] = useState(initial);
  const create = useCreateBudget();
  const update = useUpdateBudget();
  const mutation = budget ? update : create;
  const toast = useToast();
  const errors = fieldErrors(mutation.error);
  const dirty = JSON.stringify(form) !== JSON.stringify(initial) && !mutation.isSuccess;
  const blocker = useUnsavedChanges(dirty);
  const [localError, setLocalError] = useState<string | null>(null);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const limit = form.limit.trim();
    if (!DECIMAL.test(limit)) {
      setLocalError("Enter the monthly limit as an amount like 250.00.");
      return;
    }
    setLocalError(null);
    const thresholds = parseThresholds(form.thresholds);
    const done = (b: Budget) => {
      toast.success(budget ? `${b.name} budget updated.` : `${b.name} budget created.`);
      onClose();
    };
    if (budget) {
      update.mutate(
        {
          id: budget.id,
          name: form.name.trim(),
          monthly_limit: limit,
          thresholds,
          status: form.status as Budget["status"],
        },
        { onSuccess: done },
      );
    } else {
      create.mutate(
        {
          name: form.name.trim(),
          scope: form.scope,
          scope_value: form.scope === "tenant" ? null : form.scopeValue.trim(),
          currency: "USD",
          monthly_limit: limit,
          thresholds,
        },
        { onSuccess: done },
      );
    }
  };

  const shown = ["name", "scope", "scope_value", "monthly_limit", "thresholds", "status"];
  const other = Object.entries(errors).filter(([field]) => !shown.includes(field));
  return (
    <>
      <Dialog
        open
        onOpenChange={(open) => !open && onClose()}
        title={budget ? `Edit ${budget.name} budget` : "New budget"}
        description={
          budget
            ? "Changes apply to this month's spend straight away."
            : "Monthly and advisory: crossing a threshold warns, it never stops runs."
        }
        footer={
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" form="budget-form" variant="primary" loading={mutation.isPending}>
              {budget ? "Save budget" : "Create budget"}
            </Button>
          </>
        }
      >
        <form id="budget-form" className="flex flex-col gap-4" onSubmit={submit} noValidate>
          {localError ? <InlineNotice tone="bad">{localError}</InlineNotice> : null}
          {mutation.isError && (!Object.keys(errors).length || other.length) ? (
            <InlineNotice tone="bad">
              {errorMessage(mutation.error)}
              {other.map(([field, issue]) => ` ${field}: ${issue}`).join("")}
            </InlineNotice>
          ) : null}
          <Field label="Name" error={errors.name} required>
            {(p) => (
              <TextInput
                {...p}
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            )}
          </Field>
          {budget ? null : (
            <>
              <Field label="Applies to" error={errors.scope}>
                {(p) => (
                  <Select
                    {...p}
                    value={form.scope}
                    onChange={(e) =>
                      setForm({ ...form, scope: e.target.value as BudgetScope, scopeValue: "" })
                    }
                  >
                    {(Object.keys(SCOPE_LABEL) as BudgetScope[]).map((x) => (
                      <option key={x} value={x}>
                        {SCOPE_LABEL[x]}
                      </option>
                    ))}
                  </Select>
                )}
              </Field>
              {form.scope === "tenant" ? null : (
                <Field label={SCOPE_LABEL[form.scope]} error={errors.scope_value} required>
                  {(p) =>
                    form.scope === "agent" || form.scope === "source" ? (
                      <Select
                        {...p}
                        value={form.scopeValue}
                        onChange={(e) => setForm({ ...form, scopeValue: e.target.value })}
                      >
                        <option value="">Choose…</option>
                        {form.scope === "agent"
                          ? [...(agents ?? [])].map(([id, name]) => (
                              <option key={id} value={id}>
                                {name}
                              </option>
                            ))
                          : SOURCES.map((x) => (
                              <option key={x} value={x}>
                                {SOURCE_LABEL[x]}
                              </option>
                            ))}
                      </Select>
                    ) : (
                      <TextInput
                        {...p}
                        value={form.scopeValue}
                        onChange={(e) => setForm({ ...form, scopeValue: e.target.value })}
                      />
                    )
                  }
                </Field>
              )}
            </>
          )}
          <Field label="Monthly limit (USD)" error={errors.monthly_limit} required>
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
          <Field
            label="Warn at (% of limit)"
            hint="Comma-separated, ascending, for example 50, 80, 100."
            error={errors.thresholds}
          >
            {(p) => (
              <TextInput
                {...p}
                className="num"
                value={form.thresholds}
                onChange={(e) => setForm({ ...form, thresholds: e.target.value })}
              />
            )}
          </Field>
          {budget ? (
            <Field label="Status" error={errors.status}>
              {(p) => (
                <Select
                  {...p}
                  value={form.status}
                  onChange={(e) => setForm({ ...form, status: e.target.value as Budget["status"] })}
                >
                  <option value="active">Active</option>
                  <option value="archived">Archived</option>
                </Select>
              )}
            </Field>
          ) : null}
        </form>
      </Dialog>
      <UnsavedChangesDialog blocker={blocker} />
    </>
  );
}

function PriceVersionsTab() {
  const versions = usePriceVersions();
  const canWrite = useCan("finops.price.write");
  const canReprice = useCan("finops.reprice.run");
  const [creating, setCreating] = useState(false);
  const [repricing, setRepricing] = useState(false);
  const fmt = (v: string | null | undefined) =>
    v == null ? <span className="text-muted">—</span> : <span className="num">${v}</span>;
  return (
    <div className="flex flex-col gap-3">
      {canWrite || canReprice ? (
        <div className="flex justify-end gap-2">
          {canReprice ? (
            <Button icon={<RefreshCw aria-hidden="true" />} onClick={() => setRepricing(true)}>
              Reprice usage
            </Button>
          ) : null}
          {canWrite ? (
            <Button
              variant="primary"
              icon={<Plus aria-hidden="true" />}
              onClick={() => setCreating(true)}
            >
              New price version
            </Button>
          ) : null}
        </div>
      ) : null}
      <Panel>
        <QueryView
          query={versions}
          moduleName="FinOps"
          isEmpty={(d) => d.items.length === 0}
          empty={
            <EmptyState title="No price versions">
              Known models get their public API list price once they have usage; others stay
              unpriced until a price version exists.
            </EmptyState>
          }
        >
          {(data) => (
            <>
              <Table label="Price versions">
                <thead>
                  <tr>
                    <TH>Model</TH>
                    <TH className="hidden md:table-cell">Provider</TH>
                    {RATE_CATEGORIES.map((c) => (
                      <TH
                        key={c.key}
                        align="right"
                        className={
                          c.key === "cache_read" || c.key === "cache_write"
                            ? "hidden lg:table-cell"
                            : undefined
                        }
                      >
                        {c.label}
                      </TH>
                    ))}
                    <TH>Version</TH>
                    <TH className="hidden md:table-cell">Effective</TH>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((v) => (
                    <TR key={v.id}>
                      <TD className="code text-[12.5px]">{v.model}</TD>
                      <TD className="hidden md:table-cell">{v.provider}</TD>
                      {RATE_CATEGORIES.map((c) => (
                        <TD
                          key={c.key}
                          align="right"
                          className={
                            c.key === "cache_read" || c.key === "cache_write"
                              ? "hidden lg:table-cell"
                              : undefined
                          }
                        >
                          {fmt(v.rates[c.key])}
                        </TD>
                      ))}
                      <TD>
                        <span className="code text-xs">{v.rate_version}</span>
                        {v.note ? <span className="block text-xs text-muted">{v.note}</span> : null}
                      </TD>
                      <TD className="hidden md:table-cell">{formatDate(v.effective_from)}</TD>
                    </TR>
                  ))}
                </tbody>
              </Table>
              <PanelFooter>
                {data.items[0]?.currency ?? "USD"} per million tokens. A new version applies from
                its effective date; past estimates keep the version they used until you reprice
                them.
              </PanelFooter>
            </>
          )}
        </QueryView>
      </Panel>
      {creating ? <PriceVersionDialog onClose={() => setCreating(false)} /> : null}
      {repricing ? <RepriceDialog onClose={() => setRepricing(false)} /> : null}
    </div>
  );
}

function RepriceDialog({ onClose }: { onClose: () => void }) {
  const day = (offset: number) =>
    new Date(Date.now() + offset * 86_400_000).toISOString().slice(0, 10);
  const initial = { from: day(-90), to: day(0), provider: "", model: "", reason: "" };
  const [form, setForm] = useState(initial);
  const run = useRunRepricing();
  const toast = useToast();
  const errors = fieldErrors(run.error);
  const dirty = JSON.stringify(form) !== JSON.stringify(initial) && !run.isSuccess;
  const blocker = useUnsavedChanges(dirty);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    const until = new Date(`${form.to}T00:00:00Z`);
    until.setUTCDate(until.getUTCDate() + 1);
    run.mutate(
      {
        from: `${form.from}T00:00:00Z`,
        until: Number.isNaN(until.getTime()) ? form.to : until.toISOString(),
        provider: form.provider.trim() || null,
        model: form.model.trim() || null,
        reason: form.reason.trim(),
      },
      {
        onSuccess: (r) => {
          toast.success(
            `Repriced ${formatCount(r.changed)} of ${formatCount(r.examined)} usage ${
              r.examined === 1 ? "line" : "lines"
            }.`,
          );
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
        title="Reprice usage"
        description="Applies the price versions in effect at each line's time to estimated and unpriced lines in the window. Provider-reported costs never change. Every run is audited."
        footer={
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" form="reprice-form" variant="primary" loading={run.isPending}>
              Reprice
            </Button>
          </>
        }
      >
        <form id="reprice-form" className="flex flex-col gap-4" onSubmit={submit} noValidate>
          {run.isError && !Object.keys(errors).length ? (
            <InlineNotice tone="bad">{errorMessage(run.error)}</InlineNotice>
          ) : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="From (UTC)" error={errors.from} required>
              {(p) => (
                <TextInput
                  {...p}
                  type="date"
                  value={form.from}
                  onChange={(e) => setForm({ ...form, from: e.target.value })}
                />
              )}
            </Field>
            <Field label="To (UTC, inclusive)" error={errors.until} required>
              {(p) => (
                <TextInput
                  {...p}
                  type="date"
                  value={form.to}
                  onChange={(e) => setForm({ ...form, to: e.target.value })}
                />
              )}
            </Field>
            <Field
              label="Provider"
              hint="Optional. Leave empty for all providers."
              error={errors.provider}
            >
              {(p) => (
                <TextInput
                  {...p}
                  value={form.provider}
                  onChange={(e) => setForm({ ...form, provider: e.target.value })}
                />
              )}
            </Field>
            <Field label="Model" hint="Optional. Leave empty for all models." error={errors.model}>
              {(p) => (
                <TextInput
                  {...p}
                  className="code"
                  value={form.model}
                  onChange={(e) => setForm({ ...form, model: e.target.value })}
                />
              )}
            </Field>
          </div>
          <Field
            label="Reason"
            hint="Recorded in the repricing audit."
            error={errors.reason}
            required
          >
            {(p) => (
              <TextInput
                {...p}
                value={form.reason}
                onChange={(e) => setForm({ ...form, reason: e.target.value })}
              />
            )}
          </Field>
        </form>
      </Dialog>
      <UnsavedChangesDialog blocker={blocker} />
    </>
  );
}

function PriceVersionDialog({ onClose }: { onClose: () => void }) {
  const today = new Date().toISOString().slice(0, 10);
  const initial = {
    provider: "",
    model: "",
    effective: today,
    note: "",
    rates: { input_uncached: "", cache_read: "", cache_write: "", output: "" } as Record<
      RateCategory,
      string
    >,
  };
  const [form, setForm] = useState(initial);
  const create = useCreatePriceVersion();
  const toast = useToast();
  const errors = fieldErrors(create.error);
  const dirty = JSON.stringify(form) !== JSON.stringify(initial) && !create.isSuccess;
  const blocker = useUnsavedChanges(dirty);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    create.mutate(
      {
        provider: form.provider.trim(),
        model: form.model.trim(),
        currency: "USD",
        effective_from: `${form.effective}T00:00:00Z`,
        note: form.note.trim() || null,
        rates: Object.fromEntries(
          RATE_CATEGORIES.map((c) => [c.key, form.rates[c.key].trim() || null]),
        ),
      },
      {
        onSuccess: (v) => {
          toast.success(`Price version ${v.rate_version} created for ${v.model}.`);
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
        title="New price version"
        description="USD per million tokens. Leave a category empty when the model doesn't bill it."
        footer={
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button type="submit" form="price-form" variant="primary" loading={create.isPending}>
              Create price version
            </Button>
          </>
        }
      >
        <form id="price-form" className="flex flex-col gap-4" onSubmit={submit} noValidate>
          {create.isError ? (
            <InlineNotice tone="bad">
              {errorMessage(create.error)}
              {errors.rates ? ` ${errors.rates}` : ""}
            </InlineNotice>
          ) : null}
          <div className="grid gap-4 sm:grid-cols-2">
            <Field label="Provider" error={errors.provider} required>
              {(p) => (
                <TextInput
                  {...p}
                  value={form.provider}
                  onChange={(e) => setForm({ ...form, provider: e.target.value })}
                />
              )}
            </Field>
            <Field label="Model" error={errors.model} required>
              {(p) => (
                <TextInput
                  {...p}
                  className="code"
                  value={form.model}
                  onChange={(e) => setForm({ ...form, model: e.target.value })}
                />
              )}
            </Field>
          </div>
          <Field label="Effective from (UTC)" error={errors.effective_from} required>
            {(p) => (
              <TextInput
                {...p}
                type="date"
                value={form.effective}
                onChange={(e) => setForm({ ...form, effective: e.target.value })}
              />
            )}
          </Field>
          <div className="grid gap-4 sm:grid-cols-2">
            {RATE_CATEGORIES.map((c) => (
              <Field key={c.key} label={`${c.label} (USD / 1M)`} error={errors[`rates.${c.key}`]}>
                {(p) => (
                  <TextInput
                    {...p}
                    inputMode="decimal"
                    className="num"
                    value={form.rates[c.key]}
                    onChange={(e) =>
                      setForm({ ...form, rates: { ...form.rates, [c.key]: e.target.value } })
                    }
                  />
                )}
              </Field>
            ))}
          </div>
          <Field label="Note" error={errors.note}>
            {(p) => (
              <TextInput
                {...p}
                value={form.note}
                onChange={(e) => setForm({ ...form, note: e.target.value })}
              />
            )}
          </Field>
        </form>
      </Dialog>
      <UnsavedChangesDialog blocker={blocker} />
    </>
  );
}
