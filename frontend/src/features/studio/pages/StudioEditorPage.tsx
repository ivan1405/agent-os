import { Play, Save, Upload } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link, useParams } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { CapabilityBoundary } from "@/components/domain/CapabilityBoundary";
import { CostValue } from "@/components/domain/Cost";
import { SimulatedTag, StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { CodeBlock } from "@/components/ui/CodeBlock";
import { ConfirmDialog } from "@/components/ui/Dialog";
import { Checkbox, Field, Select, TextArea, TextInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Panel, PanelFooter, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState, InlineNotice, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";
import { UnsavedChangesDialog } from "@/components/ui/UnsavedChangesDialog";
import { usePeopleDirectory } from "@/features/identity/api";
import { VISIBILITY_LABEL } from "@/features/registry/api";
import {
  RUN_MODE_LABEL,
  RUN_STATUS_LABEL,
  RUN_STATUS_TONE,
  executionLabel,
  isTerminal,
  runPricing,
  useRun,
  useRuns,
  useRuntimeTools,
  useStartRun,
} from "@/features/runtime/api";
import { ApiError } from "@/lib/api/client";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useCan, useModuleState } from "@/lib/capabilities/CapabilitiesProvider";
import { formatCount, formatDuration, formatRelative } from "@/lib/format";
import { useUnsavedChanges } from "@/lib/hooks/useUnsavedChanges";
import {
  useDraft,
  useDraftVersions,
  usePublishDraft,
  useSaveDraft,
  useStudioOptions,
  type Draft,
  type DraftVisibility,
} from "../api";

export function StudioEditorPage() {
  const { draftId = "" } = useParams();
  const draft = useDraft(draftId);
  return (
    <PageFrame
      title={draft.data ? `${draft.data.name} · Studio` : "Studio"}
      crumb={draft.data?.name}
    >
      <QueryView
        query={draft}
        moduleName="Studio"
        loading={<LoadingState label="Loading draft" rows={8} />}
      >
        {(d) => <Editor key={d.id} draft={d} onReload={() => void draft.refetch()} />}
      </QueryView>
    </PageFrame>
  );
}

interface Local {
  name: string;
  description: string;
  instructions: string;
  provider: string;
  model: string;
  tools: string[];
  input_schema: string;
  visibility: DraftVisibility;
  test_inputs: Record<string, unknown>[];
}

function fromDraft(d: Draft): Local {
  return {
    name: d.name,
    description: d.description,
    instructions: d.instructions,
    provider: d.model?.provider ?? "",
    model: d.model?.model ?? "",
    tools: d.tools,
    input_schema: d.input_schema ? JSON.stringify(d.input_schema, null, 2) : "",
    visibility: d.visibility,
    test_inputs: d.test_inputs,
  };
}

function parseObject(text: string): Record<string, unknown> | null {
  try {
    const value: unknown = JSON.parse(text);
    return value && typeof value === "object" && !Array.isArray(value)
      ? (value as Record<string, unknown>)
      : null;
  } catch {
    return null;
  }
}

function toYaml(local: Local, revision: number): string {
  const indent = (text: string) =>
    text
      .split("\n")
      .map((l) => `  ${l}`)
      .join("\n");
  return [
    `name: ${local.name}`,
    `revision: ${revision}`,
    `visibility: ${local.visibility}`,
    "model:",
    `  provider: ${local.provider}`,
    `  model: ${local.model}`,
    `tools: [${local.tools.join(", ")}]`,
    "description: |",
    indent(local.description),
    "instructions: |",
    indent(local.instructions),
    `input_schema: ${local.input_schema ? JSON.stringify(JSON.parse(local.input_schema)) : "null"}`,
  ].join("\n");
}

function Editor({ draft, onReload }: { draft: Draft; onReload: () => void }) {
  const [local, setLocal] = useState<Local>(() => fromDraft(draft));
  const [revision, setRevision] = useState(draft.revision);
  if (draft.revision !== revision) {
    setRevision(draft.revision);
    setLocal(fromDraft(draft));
  }
  const [view, setView] = useState<"form" | "yaml">("form");
  const [confirmPublish, setConfirmPublish] = useState(false);
  const dirty = JSON.stringify(local) !== JSON.stringify(fromDraft(draft));
  // A draft saved without a model shows the default choice; saving it must stay possible.
  const unsavedModel = !draft.model;
  const blocker = useUnsavedChanges(dirty);
  const options = useStudioOptions();
  const tools = useRuntimeTools(useModuleState("runtime") === "available");
  const people = usePeopleDirectory();
  const save = useSaveDraft(draft.id);
  const publish = usePublishDraft(draft.id);
  const canSave = useCan("studio.draft.write");
  const canPublish = useCan("studio.draft.publish");
  const toast = useToast();
  const conflict =
    save.error instanceof ApiError && (save.error.status === 412 || save.error.status === 409);
  const errors = fieldErrors(save.error);
  const schema = local.input_schema.trim() ? parseObject(local.input_schema) : null;
  const schemaError =
    local.input_schema.trim() && !schema ? "Enter a JSON object, or leave it empty." : null;
  const nextVersion = (draft.latest_version ?? 0) + 1;
  const providers = options.data?.providers ?? (local.provider ? [local.provider] : []);
  const localModels = options.data?.local_models ?? [local.model];

  const update = (patch: Partial<Local>) => setLocal((d) => ({ ...d, ...patch }));
  const doSave = () => {
    if (schemaError) return;
    save.mutate(
      {
        revision: draft.revision,
        patch: {
          name: local.name,
          description: local.description,
          instructions: local.instructions,
          model: {
            ...(draft.model?.parameters ? { parameters: draft.model.parameters } : {}),
            provider: local.provider,
            model: local.model,
          },
          tools: local.tools,
          input_schema: schema,
          test_inputs: local.test_inputs,
          visibility: local.visibility,
        },
      },
      { onSuccess: (d) => toast.success(`Saved revision ${d.revision}.`) },
    );
  };
  const doPublish = () =>
    publish.mutate(
      { revision: draft.revision },
      {
        onSuccess: (p) => {
          setConfirmPublish(false);
          toast.success(`Published ${draft.name} v${p.version} from revision ${p.draft_revision}.`);
        },
        onError: (e) => {
          setConfirmPublish(false);
          toast.error(errorMessage(e));
        },
      },
    );

  return (
    <>
      <PageHeader
        title={draft.name}
        meta={
          <StatusPill tone={dirty ? "warn" : "neutral"}>
            Draft r{draft.revision} · {dirty ? "unsaved changes" : "saved"}
          </StatusPill>
        }
        description={
          <>
            {draft.latest_version
              ? `Latest published v${draft.latest_version}`
              : "Not published yet"}{" "}
            · last saved {formatRelative(draft.updated_at)} by {people(draft.updated_by)}
          </>
        }
        actions={
          <>
            {draft.agent_id ? (
              <Link
                to={`/registry/${draft.agent_id}`}
                className="px-2 text-sm text-accent-text hover:underline"
              >
                View in Registry
              </Link>
            ) : null}
            {canSave ? (
              <Button
                icon={<Save aria-hidden="true" />}
                onClick={doSave}
                disabled={(!dirty && !unsavedModel) || !!schemaError}
                loading={save.isPending}
              >
                Save draft
              </Button>
            ) : null}
            {canPublish ? (
              <Button
                variant="primary"
                icon={<Upload aria-hidden="true" />}
                onClick={() => setConfirmPublish(true)}
                disabled={dirty || !draft.validation.valid}
                title={
                  dirty
                    ? "Save your changes before publishing"
                    : !draft.validation.valid
                      ? "Fix the problems listed above first"
                      : undefined
                }
              >
                Publish v{nextVersion}
              </Button>
            ) : null}
          </>
        }
      />
      {conflict ? (
        <InlineNotice tone="warn">
          <span className="flex flex-wrap items-center gap-3">
            Someone saved this draft after you opened it. {errorMessage(save.error)}
            <Button
              size="sm"
              onClick={() => {
                save.reset();
                onReload();
              }}
            >
              Reload latest (discards your edits)
            </Button>
          </span>
        </InlineNotice>
      ) : save.isError && !Object.keys(errors).length ? (
        <InlineNotice tone="bad">{errorMessage(save.error)}</InlineNotice>
      ) : null}
      {!draft.validation.valid && !dirty ? (
        <InlineNotice tone="warn">
          Fix these before publishing:
          <ul className="mt-1 list-disc pl-5">
            {draft.validation.problems.map((p) => (
              <li key={`${p.field}-${p.issue}`}>
                <span className="code">{p.field}</span>: {p.issue}
              </li>
            ))}
          </ul>
        </InlineNotice>
      ) : null}
      <div className="grid gap-4 xl:grid-cols-2">
        <Panel aria-labelledby="definition">
          <PanelHeader
            id="definition"
            title="Definition"
            actions={
              <Segmented
                label="Definition view"
                value={view}
                onChange={setView}
                items={[
                  { value: "form", label: "Form" },
                  { value: "yaml", label: "YAML", disabled: !!schemaError },
                ]}
              />
            }
          />
          {view === "yaml" && !schemaError ? (
            <div className="p-4">
              <CodeBlock label="Definition as YAML" copy>
                {toYaml(local, draft.revision)}
              </CodeBlock>
              <p className="mt-2 text-xs text-muted">Read-only. Edit in the form view.</p>
            </div>
          ) : (
            <fieldset disabled={!canSave} className="flex flex-col gap-4 p-4">
              <div className="grid gap-4 sm:grid-cols-2">
                <Field label="Name" error={errors.name}>
                  {(p) => (
                    <TextInput
                      {...p}
                      value={local.name}
                      onChange={(e) => update({ name: e.target.value })}
                    />
                  )}
                </Field>
                <Field label="Visibility" error={errors.visibility}>
                  {(p) => (
                    <Select
                      {...p}
                      value={local.visibility}
                      onChange={(e) => update({ visibility: e.target.value as DraftVisibility })}
                    >
                      {(Object.keys(VISIBILITY_LABEL) as DraftVisibility[]).map((v) => (
                        <option key={v} value={v}>
                          {VISIBILITY_LABEL[v]}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
              </div>
              <Field label="Description" error={errors.description}>
                {(p) => (
                  <TextArea
                    {...p}
                    className="min-h-14"
                    value={local.description}
                    onChange={(e) => update({ description: e.target.value })}
                  />
                )}
              </Field>
              <Field label="Instructions" error={errors.instructions}>
                {(p) => (
                  <TextArea
                    {...p}
                    className="code min-h-48 text-[12.5px]"
                    value={local.instructions}
                    onChange={(e) => update({ instructions: e.target.value })}
                  />
                )}
              </Field>
              <div className="grid gap-4 sm:grid-cols-2">
                <Field
                  label="Provider"
                  error={errors.model}
                  hint={
                    local.provider === "local"
                      ? "Deterministic local provider: runs are simulated and cost nothing."
                      : "Runs go through the model gateway when live inference is enabled."
                  }
                >
                  {(p) => (
                    <Select
                      {...p}
                      value={local.provider}
                      onChange={(e) =>
                        update({
                          provider: e.target.value,
                          model:
                            e.target.value === "local" ? (localModels[0] ?? "deterministic") : "",
                        })
                      }
                    >
                      {local.provider ? null : <option value="">Choose a provider</option>}
                      {providers.map((v) => (
                        <option key={v} value={v}>
                          {v}
                        </option>
                      ))}
                    </Select>
                  )}
                </Field>
                <Field label="Model">
                  {(p) =>
                    local.provider === "local" ? (
                      <Select
                        {...p}
                        value={local.model}
                        onChange={(e) => update({ model: e.target.value })}
                      >
                        {localModels.map((m) => (
                          <option key={m} value={m}>
                            {m}
                          </option>
                        ))}
                      </Select>
                    ) : (
                      <TextInput
                        {...p}
                        className="code"
                        value={local.model}
                        onChange={(e) => update({ model: e.target.value })}
                      />
                    )
                  }
                </Field>
              </div>
              <fieldset>
                <legend className="mb-1.5 text-[12.5px] font-medium">Tools</legend>
                {(options.data?.tools ?? []).length === 0 ? (
                  <p className="text-sm text-muted">
                    No tools available. This agent can only answer from its instructions.
                  </p>
                ) : (
                  <ul className="flex flex-col divide-y divide-line-soft rounded-md border border-line">
                    {(options.data?.tools ?? []).map((id) => {
                      const tool = tools.data?.items.find((t) => t.id === id);
                      return (
                        <li key={id} className="flex items-center gap-3 px-3 py-2">
                          <Checkbox
                            id={`tool-${id}`}
                            checked={local.tools.includes(id)}
                            onChange={(e) =>
                              update({
                                tools: e.target.checked
                                  ? [...local.tools, id]
                                  : local.tools.filter((t) => t !== id),
                              })
                            }
                          />
                          <label htmlFor={`tool-${id}`} className="min-w-0 flex-1">
                            <span className="code text-[12.5px]">{id}</span>
                            {tool ? (
                              <span className="block text-xs text-muted">{tool.description}</span>
                            ) : null}
                          </label>
                          {tool?.data === "synthetic_seed" ? (
                            <SimulatedTag>Synthetic data</SimulatedTag>
                          ) : null}
                        </li>
                      );
                    })}
                  </ul>
                )}
              </fieldset>
              <Field
                label="Input schema"
                error={schemaError ?? errors.input_schema}
                hint="Optional JSON Schema for the run input."
              >
                {(p) => (
                  <TextArea
                    {...p}
                    className="code min-h-20 text-[12.5px]"
                    value={local.input_schema}
                    onChange={(e) => update({ input_schema: e.target.value })}
                  />
                )}
              </Field>
            </fieldset>
          )}
        </Panel>
        <Panel aria-labelledby="playground">
          <PanelHeader
            id="playground"
            title="Playground"
            subtitle="Runs use an exact published version"
          />
          <CapabilityBoundary moduleId="runtime">
            <Playground
              draft={draft}
              dirty={dirty}
              onSaveInput={(input) => update({ test_inputs: [...local.test_inputs, input] })}
              canSaveInput={canSave}
            />
          </CapabilityBoundary>
        </Panel>
      </div>
      <div className="grid gap-4 xl:grid-cols-2">
        <PublishedVersions draft={draft} />
        {draft.agent_id ? (
          <CapabilityBoundary moduleId="runtime" hideWhenMissing>
            <DraftRuns agentId={draft.agent_id} />
          </CapabilityBoundary>
        ) : null}
      </div>
      <ConfirmDialog
        open={confirmPublish}
        onOpenChange={setConfirmPublish}
        title={`Publish ${draft.name} v${nextVersion}?`}
        description={`Revision ${draft.revision} becomes immutable version ${nextVersion}. Channels can only use it after it's approved.`}
        confirmLabel={`Publish v${nextVersion}`}
        onConfirm={doPublish}
        busy={publish.isPending}
      />
      <UnsavedChangesDialog blocker={blocker} />
    </>
  );
}

function Playground({
  draft,
  dirty,
  onSaveInput,
  canSaveInput,
}: {
  draft: Draft;
  dirty: boolean;
  onSaveInput: (input: Record<string, unknown>) => void;
  canSaveInput: boolean;
}) {
  const versions = useDraftVersions(draft.id, draft.latest_version !== null);
  const published = versions.data?.items ?? [];
  const [version, setVersion] = useState<number | null>(draft.latest_version);
  const [input, setInput] = useState(() =>
    JSON.stringify(draft.test_inputs[0] ?? { message: "Hello" }, null, 2),
  );
  const [inputError, setInputError] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const start = useStartRun();
  const run = useRun(runId);
  const canRun = useCan("runtime.run.create");
  const result = run.data;
  const selected = version ?? draft.latest_version;
  const source = published.find((p) => p.version === selected);

  if (!draft.agent_id || draft.latest_version === null || selected === null) {
    return (
      <EmptyState title="Publish to run" compact>
        Runs always use an exact published version. Publish this draft to create v1, then run it
        here.
      </EmptyState>
    );
  }
  const agentId = draft.agent_id;

  const go = () => {
    const parsed = parseObject(input);
    if (!parsed) return setInputError("Enter the input as a JSON object.");
    setInputError(null);
    start.mutate(
      { agent_id: agentId, agent_version: selected, input: parsed, mode: "playground" },
      { onSuccess: (r) => setRunId(r.id) },
    );
  };

  return (
    <div className="flex flex-col">
      <div className="flex flex-col gap-3 p-4">
        <Field label="Version">
          {(p) => (
            <Select
              {...p}
              value={String(selected)}
              onChange={(e) => setVersion(Number(e.target.value))}
            >
              {(published.length ? published.map((x) => x.version) : [selected]).map((v) => (
                <option key={v} value={v}>
                  v{v}
                  {v === draft.latest_version ? " · latest" : ""}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {dirty || (source && source.draft_revision < draft.revision) ? (
          <InlineNotice tone="warn">
            v{selected} was published from revision r{source?.draft_revision ?? "?"}; the draft is
            at r{draft.revision}
            {dirty ? " with unsaved changes" : ""}. Publish to run your latest edits.
          </InlineNotice>
        ) : null}
        <Field label="Test input" error={inputError} hint="A JSON object.">
          {(p) => (
            <TextArea
              {...p}
              className="code min-h-28 text-[12.5px]"
              value={input}
              onChange={(e) => setInput(e.target.value)}
            />
          )}
        </Field>
        <div className="flex flex-wrap items-center gap-2">
          {draft.test_inputs.length ? (
            <span className="text-xs text-fg-2">Saved inputs:</span>
          ) : null}
          {draft.test_inputs.map((t, i) => (
            <Button
              key={i}
              size="sm"
              variant="ghost"
              onClick={() => setInput(JSON.stringify(t, null, 2))}
            >
              Input {i + 1}
            </Button>
          ))}
          {canSaveInput ? (
            <Button
              size="sm"
              variant="ghost"
              onClick={() => {
                const parsed = parseObject(input);
                if (parsed) onSaveInput(parsed);
                else setInputError("Enter the input as a JSON object.");
              }}
            >
              Keep as test input
            </Button>
          ) : null}
          <Button
            variant="primary"
            size="sm"
            className="ml-auto"
            icon={<Play aria-hidden="true" />}
            onClick={go}
            loading={start.isPending || (result ? !isTerminal(result.status) : false)}
            disabled={!canRun}
            title={canRun ? undefined : "Your role can't start runs"}
          >
            Run
          </Button>
        </div>
      </div>
      <div className="border-t border-line p-4" aria-live="polite">
        <h3 className="mb-2 text-[12.5px] font-medium">Output</h3>
        {start.isError ? (
          <InlineNotice tone="bad">{errorMessage(start.error)}</InlineNotice>
        ) : result ? (
          result.error ? (
            <InlineNotice tone="bad">
              <span className="code">{result.error.code}</span>: {result.error.message}
            </InlineNotice>
          ) : result.output ? (
            <CodeBlock label="Run output" copy>
              {result.output.text}
            </CodeBlock>
          ) : (
            <p className="text-sm text-muted">{RUN_STATUS_LABEL[result.status]}…</p>
          )
        ) : (
          <p className="text-sm text-muted">
            Run the agent to see its output, the exact version and how it ran.
          </p>
        )}
      </div>
      {result ? (
        <PanelFooter className="grid grid-cols-2 gap-x-4 gap-y-2 sm:grid-cols-3">
          <RunFact label="Ran">
            <span className="code text-fg">
              {draft.name} v{result.agent_version}
            </span>
          </RunFact>
          <RunFact label="Mode">
            <span className="inline-flex items-center gap-1.5 text-fg">
              {RUN_MODE_LABEL[result.mode]}
              {result.execution.simulated ? <SimulatedTag /> : null}
            </span>
          </RunFact>
          <RunFact label="Model">
            <span className="code text-fg">{executionLabel(result.execution)}</span>
          </RunFact>
          <RunFact label="Status">
            <StatusPill tone={RUN_STATUS_TONE[result.status]}>
              {RUN_STATUS_LABEL[result.status]}
            </StatusPill>
          </RunFact>
          <RunFact label="Latency">
            <span className="num text-fg">{formatDuration(result.latency_ms ?? null)}</span>
          </RunFact>
          <RunFact label="Tokens in / out">
            <span className="num text-fg">
              {formatCount(result.usage.tokens.input_uncached ?? 0)} /{" "}
              {formatCount(result.usage.tokens.output ?? 0)}
            </span>
          </RunFact>
          <RunFact label="Estimated cost">
            <CostValue
              cost={result.usage.estimated_cost}
              status={runPricing(result)}
              precise
              unmeteredLabel={result.execution.simulated ? "None (simulated)" : "Unpriced"}
            />
          </RunFact>
          <RunFact label="Run">
            <Link to={`/runs/${result.id}`} className="code text-accent-text hover:underline">
              {result.id}
            </Link>
          </RunFact>
        </PanelFooter>
      ) : null}
    </div>
  );
}

function RunFact({ label, children }: { label: string; children: ReactNode }) {
  return (
    <div className="min-w-0">
      <div className="text-[11.5px] text-muted">{label}</div>
      <div className="truncate">{children}</div>
    </div>
  );
}

function PublishedVersions({ draft }: { draft: Draft }) {
  const versions = useDraftVersions(draft.id);
  const people = usePeopleDirectory();
  return (
    <Panel aria-labelledby="published-versions">
      <PanelHeader id="published-versions" title="Published versions" subtitle="Immutable" />
      <QueryView
        query={versions}
        moduleName="Studio"
        compact
        loading={<LoadingState rows={3} />}
        isEmpty={(d) => d.items.length === 0}
        empty={<EmptyState title="Nothing published yet" compact />}
      >
        {(data) => (
          <Table label="Published versions">
            <thead>
              <tr>
                <TH>Version</TH>
                <TH>From</TH>
                <TH className="hidden md:table-cell">Digest</TH>
                <TH>Published</TH>
                <TH className="hidden md:table-cell">By</TH>
              </tr>
            </thead>
            <tbody>
              {data.items.map((p) => (
                <TR key={p.version}>
                  <TD className="code text-xs">v{p.version}</TD>
                  <TD className="code text-xs">r{p.draft_revision}</TD>
                  <TD className="code hidden max-w-[160px] truncate text-xs text-fg-2 md:table-cell">
                    {p.digest}
                  </TD>
                  <TD>{formatRelative(p.published_at)}</TD>
                  <TD className="hidden md:table-cell">{people(p.published_by)}</TD>
                </TR>
              ))}
            </tbody>
          </Table>
        )}
      </QueryView>
    </Panel>
  );
}

function DraftRuns({ agentId }: { agentId: string }) {
  const runs = useRuns({ agentId }, 5);
  return (
    <Panel aria-labelledby="draft-runs">
      <PanelHeader
        id="draft-runs"
        title="Recent runs of this agent"
        actions={
          <Link to={`/runs?agent=${agentId}`} className="text-sm text-accent-text hover:underline">
            All runs
          </Link>
        }
      />
      <QueryView
        query={runs}
        moduleName="Runtime"
        compact
        loading={<LoadingState rows={3} />}
        isEmpty={(d) => d.items.length === 0}
        empty={<EmptyState title="No runs yet" compact />}
      >
        {(data) => (
          <Table label="Recent runs of this agent">
            <thead>
              <tr>
                <TH>Run</TH>
                <TH>Version</TH>
                <TH className="hidden md:table-cell">Mode</TH>
                <TH>Status</TH>
                <TH align="right">Latency</TH>
                <TH className="hidden md:table-cell">Started</TH>
              </tr>
            </thead>
            <tbody>
              {data.items.map((r) => (
                <TR key={r.id}>
                  <TD>
                    <Link to={`/runs/${r.id}`} className="code text-xs hover:underline">
                      {r.id.slice(0, 12)}
                    </Link>
                  </TD>
                  <TD className="code text-xs">v{r.agent_version}</TD>
                  <TD className="hidden md:table-cell">{RUN_MODE_LABEL[r.mode]}</TD>
                  <TD>
                    <StatusPill tone={RUN_STATUS_TONE[r.status]}>
                      {RUN_STATUS_LABEL[r.status]}
                    </StatusPill>
                  </TD>
                  <TD align="right" className="num">
                    {formatDuration(r.latency_ms ?? null)}
                  </TD>
                  <TD className="hidden md:table-cell">{formatRelative(r.created_at)}</TD>
                </TR>
              ))}
            </tbody>
          </Table>
        )}
      </QueryView>
    </Panel>
  );
}
