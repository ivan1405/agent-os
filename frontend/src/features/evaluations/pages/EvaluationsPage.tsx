import { FileSearch, Play, Plus } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Checkbox, Field, FilterSelect, Select, TextArea, TextInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { KeyValues, Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState, InlineNotice, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";
import { useAgentDirectory } from "@/features/registry/api";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatDateTime, formatRelative } from "@/lib/format";
import { useCursor, useSearchState } from "@/lib/hooks/useSearchState";
import {
  CASE_STATUS,
  MODE_LABEL,
  OUTCOME,
  passRateText,
  useCases,
  useCreateDataset,
  useCreateEvalRun,
  useDatasets,
  useEvalRun,
  useEvalRuns,
  type Dataset,
  type EvalRunMode,
  type EvalRunSummary,
} from "../api";

const DEFAULTS: Record<"dataset", string> = { dataset: "" };

function Outcome({ run }: { run: Pick<EvalRunSummary, "outcome" | "failed" | "errored"> }) {
  const o = OUTCOME[run.outcome];
  const detail =
    run.outcome === "failed"
      ? ` · ${run.failed} failed`
      : run.errored
        ? ` · ${run.errored} errored`
        : "";
  return (
    <StatusPill tone={o.tone}>
      {o.label}
      {detail}
    </StatusPill>
  );
}

export function EvaluationsPage() {
  const datasets = useDatasets({});
  const latest = useEvalRuns({}, 50);
  const agents = useAgentDirectory();
  const canRun = useCan("evaluations.run.create");
  const [starting, setStarting] = useState<Dataset | null | "pick">(null);
  const [viewing, setViewing] = useState<string | null>(null);
  const [creating, setCreating] = useState(false);
  const canWrite = useCan("evaluations.dataset.write");

  const latestByDataset = useMemo(() => {
    const map = new Map<string, EvalRunSummary>();
    for (const run of latest.data?.items ?? [])
      if (!map.has(run.dataset_id)) map.set(run.dataset_id, run);
    return map;
  }, [latest.data]);

  return (
    <PageFrame title="Evaluations">
      <PageHeader
        title="Evaluations"
        description="Datasets of saved cases score an exact agent version. Passing runs are the evidence approvals rely on."
        actions={
          <>
            {canWrite ? (
              <Button icon={<Plus aria-hidden="true" />} onClick={() => setCreating(true)}>
                New dataset
              </Button>
            ) : null}
            {canRun ? (
              <Button
                variant="primary"
                icon={<Play aria-hidden="true" />}
                onClick={() => setStarting("pick")}
                disabled={!datasets.data?.items.length}
              >
                Run evaluation
              </Button>
            ) : null}
          </>
        }
      />
      <Panel aria-labelledby="datasets">
        <PanelHeader id="datasets" title="Datasets" />
        <QueryView
          query={datasets}
          moduleName="Evaluations"
          compact
          loading={<LoadingState label="Loading datasets" rows={5} />}
          isEmpty={(d) => d.items.length === 0}
          empty={
            <EmptyState title="No datasets yet" compact>
              Create a dataset of cases for an agent, then run it against an exact version.
            </EmptyState>
          }
        >
          {(data) => (
            <Table label="Evaluation datasets">
              <thead>
                <tr>
                  <TH>Dataset</TH>
                  <TH>Agent</TH>
                  <TH align="right" className="hidden md:table-cell">
                    Cases
                  </TH>
                  <TH className="hidden lg:table-cell">Revision</TH>
                  <TH>Latest result</TH>
                  <TH className="hidden md:table-cell">Latest run</TH>
                  {canRun ? <TH className="sr-only">Actions</TH> : null}
                </tr>
              </thead>
              <tbody>
                {data.items.map((d) => {
                  const run = latestByDataset.get(d.id);
                  return (
                    <TR key={d.id}>
                      <TD className="font-medium">{d.name}</TD>
                      <TD>
                        <Link to={`/registry/${d.agent_id}`} className="hover:underline">
                          {agents.get(d.agent_id)?.name ?? "Agent"}
                        </Link>
                      </TD>
                      <TD align="right" className="num hidden md:table-cell">
                        {d.case_count}
                      </TD>
                      <TD className="num hidden lg:table-cell">{d.revision}</TD>
                      <TD>
                        {run ? (
                          <Outcome run={run} />
                        ) : (
                          <span className="text-muted">Never run</span>
                        )}
                      </TD>
                      <TD className="hidden md:table-cell">
                        {run ? (
                          <span>
                            <span className="code text-xs">v{run.agent_version}</span> ·{" "}
                            {formatRelative(run.created_at)}
                          </span>
                        ) : (
                          "—"
                        )}
                      </TD>
                      {canRun ? (
                        <TD align="right">
                          <Button
                            size="sm"
                            icon={<Play aria-hidden="true" />}
                            onClick={() => setStarting(d)}
                          >
                            Run<span className="sr-only"> {d.name}</span>
                          </Button>
                        </TD>
                      ) : null}
                    </TR>
                  );
                })}
              </tbody>
            </Table>
          )}
        </QueryView>
      </Panel>
      <RecentEvalRuns datasets={datasets.data?.items ?? []} onView={setViewing} />
      {starting ? (
        <StartRunDialog
          datasets={datasets.data?.items ?? []}
          initial={starting === "pick" ? null : starting}
          onClose={() => setStarting(null)}
          onStarted={(id) => {
            setStarting(null);
            setViewing(id);
          }}
        />
      ) : null}
      {viewing ? (
        <RunDialog
          runId={viewing}
          datasets={datasets.data?.items ?? []}
          onClose={() => setViewing(null)}
        />
      ) : null}
      {creating ? <NewDatasetDialog onClose={() => setCreating(false)} /> : null}
    </PageFrame>
  );
}

function RecentEvalRuns({
  datasets,
  onView,
}: {
  datasets: Dataset[];
  onView: (id: string) => void;
}) {
  const [s, set] = useSearchState(DEFAULTS);
  const { cursor, hasPrevious, next, previous } = useCursor();
  const runs = useEvalRuns({ datasetId: s.dataset || undefined, cursor });
  const agents = useAgentDirectory();
  const names = new Map(datasets.map((d) => [d.id, d.name]));
  return (
    <Panel aria-labelledby="eval-runs">
      <PanelHeader
        id="eval-runs"
        title="Recent runs"
        actions={
          <FilterSelect
            label="Dataset"
            value={s.dataset}
            onChange={(dataset) => set({ dataset })}
            options={datasets.map((d) => ({ value: d.id, label: d.name }))}
          />
        }
      />
      <QueryView
        query={runs}
        moduleName="Evaluations"
        compact
        loading={<LoadingState label="Loading runs" rows={6} />}
        isEmpty={(d) => d.items.length === 0}
        empty={<EmptyState title="No runs match" compact />}
      >
        {(data) => (
          <>
            <Table label="Recent evaluation runs">
              <thead>
                <tr>
                  <TH>Dataset</TH>
                  <TH className="hidden md:table-cell">Agent</TH>
                  <TH>Version</TH>
                  <TH className="hidden lg:table-cell">Mode</TH>
                  <TH>Result</TH>
                  <TH align="right">Passed</TH>
                  <TH className="hidden md:table-cell">When</TH>
                  <TH className="sr-only">Details</TH>
                </tr>
              </thead>
              <tbody>
                {data.items.map((r) => (
                  <TR key={r.id}>
                    <TD>{names.get(r.dataset_id) ?? "Dataset"}</TD>
                    <TD className="hidden md:table-cell">
                      {agents.get(r.agent_id)?.name ?? "Agent"}
                    </TD>
                    <TD className="code text-xs">v{r.agent_version}</TD>
                    <TD className="hidden lg:table-cell">{MODE_LABEL[r.mode]}</TD>
                    <TD>
                      <Outcome run={r} />
                    </TD>
                    <TD align="right" className="num">
                      {r.passed}/{r.total}
                    </TD>
                    <TD className="hidden md:table-cell">{formatRelative(r.created_at)}</TD>
                    <TD align="right">
                      <Button
                        size="sm"
                        variant="ghost"
                        icon={<FileSearch aria-hidden="true" />}
                        onClick={() => onView(r.id)}
                      >
                        Details
                        <span className="sr-only">
                          {" "}
                          for v{r.agent_version} run {formatRelative(r.created_at)}
                        </span>
                      </Button>
                    </TD>
                  </TR>
                ))}
              </tbody>
            </Table>
            <Pagination
              summary="Newest first"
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

function versionFromLabel(latest: number | null | undefined): string {
  return String(latest ?? 1);
}

function StartRunDialog({
  datasets,
  initial,
  onClose,
  onStarted,
}: {
  datasets: Dataset[];
  initial: Dataset | null;
  onClose: () => void;
  onStarted: (runId: string) => void;
}) {
  const agents = useAgentDirectory();
  const canLive = useCan("evaluations.run.live");
  const [datasetId, setDatasetId] = useState(initial?.id ?? datasets[0]?.id ?? "");
  const dataset = datasets.find((d) => d.id === datasetId) ?? null;
  const [version, setVersion] = useState(() =>
    versionFromLabel(dataset ? agents.get(dataset.agent_id)?.latest_version : null),
  );
  const [mode, setMode] = useState<EvalRunMode>("supplied");
  const [authorized, setAuthorized] = useState(false);
  const [outputs, setOutputs] = useState<string | null>(null);
  const [parseError, setParseError] = useState<string | null>(null);
  const cases = useCases(mode === "supplied" ? datasetId : null);
  const create = useCreateEvalRun();
  const toast = useToast();
  const errors = fieldErrors(create.error);
  const unshownErrors = Object.entries(errors).filter(
    ([field]) =>
      !["dataset_id", "agent_version"].includes(field) &&
      !(mode === "live" && field === "authorize_live_execution"),
  );

  const template = useMemo(
    () =>
      JSON.stringify(
        (cases.data?.items ?? []).map((c) => ({ case_id: c.id, output: "" })),
        null,
        2,
      ),
    [cases.data],
  );
  const outputsText = outputs ?? template;

  const submit = () => {
    if (!dataset) return;
    let parsed: { case_id: string; output: unknown }[] | undefined;
    if (mode === "supplied") {
      try {
        const value: unknown = JSON.parse(outputsText);
        if (!Array.isArray(value)) throw new Error("not an array");
        parsed = value as { case_id: string; output: unknown }[];
      } catch {
        setParseError('Enter a JSON array of {"case_id", "output"} objects.');
        return;
      }
    }
    setParseError(null);
    create.mutate(
      {
        dataset_id: dataset.id,
        agent_version: Number(version),
        mode,
        authorize_live_execution: mode === "live" && authorized,
        outputs: parsed ?? [],
      },
      {
        onSuccess: (run) => {
          toast.success(
            `${dataset.name}: ${run.passed}/${run.total} passed on v${run.agent_version}.`,
          );
          onStarted(run.id);
        },
      },
    );
  };

  return (
    <Dialog
      open
      wide
      onOpenChange={(open) => !open && onClose()}
      title="Run evaluation"
      description="Scores one exact agent version against every active case in the dataset."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            loading={create.isPending}
            disabled={!dataset || (mode === "live" && !authorized)}
            onClick={submit}
          >
            Run
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        {create.isError && (!Object.keys(errors).length || unshownErrors.length) ? (
          <InlineNotice tone="bad">
            {errorMessage(create.error)}
            {unshownErrors.length ? (
              <ul className="mt-1 list-disc pl-5 text-xs">
                {unshownErrors.map(([field, issue]) => (
                  <li key={field}>
                    <span className="code">{field}</span>: {issue}
                  </li>
                ))}
              </ul>
            ) : null}
          </InlineNotice>
        ) : null}
        <div className="grid gap-3 sm:grid-cols-[1fr_140px]">
          <Field label="Dataset" required error={errors.dataset_id}>
            {(p) => (
              <Select
                {...p}
                value={datasetId}
                onChange={(e) => {
                  const next = datasets.find((d) => d.id === e.target.value);
                  setDatasetId(e.target.value);
                  setOutputs(null);
                  if (next) setVersion(versionFromLabel(agents.get(next.agent_id)?.latest_version));
                }}
              >
                {datasets.map((d) => (
                  <option key={d.id} value={d.id}>
                    {d.name} · {agents.get(d.agent_id)?.name ?? "Agent"}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Agent version" required error={errors.agent_version}>
            {(p) => (
              <TextInput
                {...p}
                type="number"
                min={1}
                step={1}
                inputMode="numeric"
                value={version}
                onChange={(e) => setVersion(e.target.value)}
              />
            )}
          </Field>
        </div>
        <Segmented
          label="Run mode"
          value={mode}
          onChange={setMode}
          items={[
            { value: "supplied", label: MODE_LABEL.supplied },
            { value: "live", label: MODE_LABEL.live, disabled: !canLive },
          ]}
        />
        {mode === "live" ? (
          <label className="flex items-start gap-2 text-[13px]">
            <Checkbox
              checked={authorized}
              onChange={(e) => setAuthorized(e.target.checked)}
              aria-describedby={errors.authorize_live_execution ? "live-error" : undefined}
            />
            <span>
              Run v{version} once for each case through the runtime. Live runs count toward usage
              and cost.
              {errors.authorize_live_execution ? (
                <span id="live-error" className="block text-xs text-bad-fg">
                  {errors.authorize_live_execution}
                </span>
              ) : null}
            </span>
          </label>
        ) : (
          <>
            {!canLive ? (
              <p className="text-xs text-muted">Live runs are limited to organization admins.</p>
            ) : null}
            <Field
              label="Outputs"
              hint="Paste the output your agent produced for each case. Cases without an output are marked errored."
              error={parseError}
            >
              {(p) => (
                <TextArea
                  {...p}
                  className="code min-h-48 text-xs"
                  spellCheck={false}
                  value={cases.isPending ? "Loading cases…" : outputsText}
                  readOnly={cases.isPending}
                  onChange={(e) => setOutputs(e.target.value)}
                />
              )}
            </Field>
          </>
        )}
      </div>
    </Dialog>
  );
}

function RunDialog({
  runId,
  datasets,
  onClose,
}: {
  runId: string;
  datasets: Dataset[];
  onClose: () => void;
}) {
  const run = useEvalRun(runId);
  const agents = useAgentDirectory();
  const title = run.data
    ? `${datasets.find((d) => d.id === run.data.dataset_id)?.name ?? "Dataset"} · ${agents.get(run.data.agent_id)?.name ?? "Agent"} v${run.data.agent_version}`
    : "Evaluation run";
  return (
    <Dialog open wide onOpenChange={(open) => !open && onClose()} title={title}>
      <QueryView query={run} moduleName="Evaluations" compact loading={<LoadingState rows={6} />}>
        {(r) => (
          <div className="flex flex-col gap-3">
            <KeyValues
              items={[
                { label: "Result", value: <Outcome run={r} /> },
                {
                  label: "Pass rate",
                  value: `${passRateText(r.pass_rate)} (${r.passed}/${r.total})`,
                },
                { label: "Mode", value: MODE_LABEL[r.mode] },
                { label: "Dataset revision", value: r.dataset_revision },
                {
                  label: "Version digest",
                  value: (
                    <span className="code text-xs break-all">{r.agent_digest ?? "Unknown"}</span>
                  ),
                },
                { label: "Completed", value: `${formatDateTime(r.completed_at)} UTC` },
              ]}
            />
            <Table label="Case results">
              <thead>
                <tr>
                  <TH>Case</TH>
                  <TH className="hidden md:table-cell">Check</TH>
                  <TH>Result</TH>
                  <TH>Issues</TH>
                </tr>
              </thead>
              <tbody>
                {r.results.map((c) => (
                  <TR key={c.case_id}>
                    <TD>{c.case_name}</TD>
                    <TD className="code hidden text-xs md:table-cell">
                      {c.check_kind} v{c.check_version}
                    </TD>
                    <TD>
                      <StatusPill tone={CASE_STATUS[c.status].tone}>
                        {CASE_STATUS[c.status].label}
                      </StatusPill>
                    </TD>
                    <TD className="text-xs">
                      {c.issues.length
                        ? c.issues
                            .map((i) => `${i.field}: ${i.issue.replace(/_/g, " ")}`)
                            .join("; ")
                        : "—"}
                    </TD>
                  </TR>
                ))}
              </tbody>
            </Table>
          </div>
        )}
      </QueryView>
    </Dialog>
  );
}

interface CaseRow {
  id: string;
  name: string;
  input: string;
  expected: string;
}

const newCase = (): CaseRow => ({ id: crypto.randomUUID(), name: "", input: "", expected: "" });

function NewDatasetDialog({ onClose }: { onClose: () => void }) {
  const agents = useAgentDirectory();
  const options = [...agents.values()]
    .filter((a) => a.latest_version !== null)
    .sort((a, b) => a.name.localeCompare(b.name));
  const [agentId, setAgentId] = useState("");
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [cases, setCases] = useState<CaseRow[]>(() => [newCase()]);
  const [problem, setProblem] = useState<string | null>(null);
  const create = useCreateDataset();
  const toast = useToast();
  const errors = fieldErrors(create.error);
  const setCase = (id: string, patch: Partial<CaseRow>) =>
    setCases((rows) => rows.map((r) => (r.id === id ? { ...r, ...patch } : r)));

  const submit = () => {
    setProblem(null);
    const filled = cases.filter((c) => c.name.trim() || c.input.trim() || c.expected.trim());
    if (!agentId) return setProblem("Choose the agent these cases check.");
    if (!name.trim()) return setProblem("Name the dataset.");
    if (!filled.length) return setProblem("Add at least one case.");
    if (filled.some((c) => !c.name.trim() || !c.input.trim()))
      return setProblem("Every case needs a name and an input.");
    create.mutate(
      {
        dataset: {
          agent_id: agentId,
          name: name.trim(),
          description: description.trim() || null,
        },
        cases: filled.map((c) => ({
          name: c.name.trim(),
          input: { text: c.input },
          check: {
            kind: "exact_match",
            version: 1,
            spec: { expected: c.expected, trim: true, case_sensitive: false },
          },
        })),
      },
      {
        onSuccess: (dataset) => {
          toast.success(
            `Created ${dataset.name} with ${filled.length} case${filled.length === 1 ? "" : "s"}.`,
          );
          onClose();
        },
      },
    );
  };

  return (
    <Dialog
      open
      wide
      onOpenChange={(open) => !open && onClose()}
      title="New dataset"
      description="Cases send an input to the agent and check its output with an exact match (trimmed, case-insensitive). Use synthetic data only."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" loading={create.isPending} onClick={submit}>
            Create dataset
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        {problem ? <InlineNotice tone="bad">{problem}</InlineNotice> : null}
        {create.isError ? (
          <InlineNotice tone="bad">{errorMessage(create.error)}</InlineNotice>
        ) : null}
        <div className="grid gap-3 sm:grid-cols-2">
          <Field label="Agent" required error={errors.agent_id}>
            {(p) => (
              <Select {...p} value={agentId} onChange={(e) => setAgentId(e.target.value)}>
                <option value="">Choose an agent</option>
                {options.map((a) => (
                  <option key={a.id} value={a.id}>
                    {a.name}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Name" required error={errors.name}>
            {(p) => (
              <TextInput
                {...p}
                maxLength={120}
                value={name}
                onChange={(e) => setName(e.target.value)}
              />
            )}
          </Field>
        </div>
        <Field label="Description" error={errors.description}>
          {(p) => (
            <TextInput
              {...p}
              maxLength={2000}
              value={description}
              onChange={(e) => setDescription(e.target.value)}
            />
          )}
        </Field>
        {cases.map((c, i) => (
          <fieldset
            key={c.id}
            className="grid gap-2 rounded-md border border-line p-3 sm:grid-cols-[1fr_1.4fr_1fr_auto] sm:items-end"
          >
            <legend className="px-1 text-xs text-muted">Case {i + 1}</legend>
            <Field label={`Case ${i + 1} name`}>
              {(p) => (
                <TextInput
                  {...p}
                  maxLength={120}
                  value={c.name}
                  onChange={(e) => setCase(c.id, { name: e.target.value })}
                />
              )}
            </Field>
            <Field label={`Case ${i + 1} input`}>
              {(p) => (
                <TextInput
                  {...p}
                  value={c.input}
                  onChange={(e) => setCase(c.id, { input: e.target.value })}
                />
              )}
            </Field>
            <Field label={`Case ${i + 1} expected output`}>
              {(p) => (
                <TextInput
                  {...p}
                  value={c.expected}
                  onChange={(e) => setCase(c.id, { expected: e.target.value })}
                />
              )}
            </Field>
            <Button
              size="sm"
              disabled={cases.length === 1}
              onClick={() => setCases((rows) => rows.filter((r) => r.id !== c.id))}
            >
              Remove<span className="sr-only"> case {i + 1}</span>
            </Button>
          </fieldset>
        ))}
        <div>
          <Button
            size="sm"
            icon={<Plus aria-hidden="true" />}
            onClick={() => setCases((rows) => [...rows, newCase()])}
          >
            Add case
          </Button>
        </div>
      </div>
    </Dialog>
  );
}
