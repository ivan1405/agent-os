import { Play, Save, Upload } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { CapabilityBoundary } from "@/components/domain/CapabilityBoundary";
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
import { ApiError } from "@/lib/api/client";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useCan, useModuleState } from "@/lib/capabilities/CapabilitiesProvider";
import { formatCount, formatDuration, formatRelative } from "@/lib/format";
import { useUnsavedChanges } from "@/lib/hooks/useUnsavedChanges";
import {
  MODE_LABEL,
  RUN_STATUS_LABEL,
  RUN_STATUS_TONE,
  useRuns,
  useStartRun,
} from "@/features/runtime/api";
import {
  useDraft,
  useModels,
  usePublishDraft,
  useSaveDraft,
  type AgentDefinition,
  type Draft,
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

function toYaml(draft: Draft, def: AgentDefinition): string {
  const indent = (text: string) =>
    text
      .split("\n")
      .map((l) => `  ${l}`)
      .join("\n");
  return [
    `name: ${draft.name}`,
    `version: ${draft.draft_version}  # draft, revision ${draft.revision}`,
    `team: ${draft.team}`,
    `model: ${def.model}`,
    `fallback: ${def.fallback ?? "none"}`,
    "tools:",
    ...def.tools.map(
      (t) => `  - name: ${t.name}\n    access: ${t.access}\n    enabled: ${t.enabled}`,
    ),
    "instructions: |",
    indent(def.instructions),
    `input_schema: '${def.input_schema}'`,
  ].join("\n");
}

function Editor({ draft, onReload }: { draft: Draft; onReload: () => void }) {
  const [local, setLocal] = useState<AgentDefinition>(draft.definition);
  const [revision, setRevision] = useState(draft.revision);
  if (draft.revision !== revision) {
    setRevision(draft.revision);
    setLocal(draft.definition);
  }
  const [view, setView] = useState<"form" | "yaml">("form");
  const [confirmPublish, setConfirmPublish] = useState(false);
  const dirty = JSON.stringify(local) !== JSON.stringify(draft.definition);
  const blocker = useUnsavedChanges(dirty);
  const save = useSaveDraft(draft.id);
  const publish = usePublishDraft(draft.id);
  const canSave = useCan("studio.draft.write");
  const canPublish = useCan("studio.draft.publish");
  const gateway = useModuleState("model-gateway");
  const models = useModels(gateway === "available");
  const toast = useToast();
  const conflict = save.error instanceof ApiError && save.error.code === "conflict";
  const errors = fieldErrors(save.error);
  const liveOff = models.data ? models.data.items.every((m) => !m.live) : true;

  const update = (patch: Partial<AgentDefinition>) => setLocal((d) => ({ ...d, ...patch }));
  const doSave = () =>
    save.mutate(
      { revision: draft.revision, definition: local },
      { onSuccess: (d) => toast.success(`Saved ${d.draft_version} (revision ${d.revision}).`) },
    );
  const doPublish = () =>
    publish.mutate(
      { revision: draft.revision },
      {
        onSuccess: (result) => {
          setConfirmPublish(false);
          toast.success(
            result.approval_request_id
              ? `Published ${result.version}. An approval request was sent to tenant admins.`
              : `Published ${result.version}.`,
          );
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
            Draft {draft.draft_version} · {dirty ? "unsaved changes" : "saved"}
          </StatusPill>
        }
        description={
          <>
            {draft.base_version ? `Based on ${draft.base_version}` : "Not published yet"} · owned by{" "}
            {draft.team} · last saved {formatRelative(draft.updated_at)} by {draft.updated_by}
          </>
        }
        actions={
          <>
            <Link
              to={`/registry/${draft.agent_id}`}
              className="px-2 text-sm text-accent-text hover:underline"
            >
              View in Registry
            </Link>
            {canSave ? (
              <Button
                icon={<Save aria-hidden="true" />}
                onClick={doSave}
                disabled={!dirty}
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
                disabled={dirty}
                title={dirty ? "Save your changes before publishing" : undefined}
              >
                Publish {draft.draft_version}
              </Button>
            ) : null}
          </>
        }
      />
      {conflict ? (
        <InlineNotice tone="warn">
          <span className="flex flex-wrap items-center gap-3">
            {errorMessage(save.error)}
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
                  { value: "yaml", label: "YAML" },
                ]}
              />
            }
          />
          {view === "yaml" ? (
            <div className="p-4">
              <CodeBlock label="Definition as YAML" copy>
                {toYaml(draft, local)}
              </CodeBlock>
              <p className="mt-2 text-xs text-muted">Read-only. Edit in the form view.</p>
            </div>
          ) : (
            <fieldset disabled={!canSave} className="flex flex-col gap-4 p-4">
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
                  label="Model"
                  hint={
                    gateway !== "available"
                      ? "The model gateway is unavailable, so the model can't be changed right now."
                      : liveOff
                        ? "Live inference is off for this tenant. Runs use the deterministic local provider."
                        : undefined
                  }
                >
                  {(p) =>
                    gateway === "available" && models.data ? (
                      <Select
                        {...p}
                        value={local.model}
                        onChange={(e) => update({ model: e.target.value })}
                      >
                        {models.data.items.map((m) => (
                          <option key={m.id} value={m.id}>
                            {m.id} · {m.provider}
                          </option>
                        ))}
                      </Select>
                    ) : (
                      <TextInput {...p} className="code" value={local.model} readOnly />
                    )
                  }
                </Field>
                <Field label="Fallback">
                  {(p) => (
                    <TextInput {...p} className="code" value={local.fallback ?? "none"} readOnly />
                  )}
                </Field>
              </div>
              <fieldset>
                <legend className="mb-1.5 text-[12.5px] font-medium">Approved tools</legend>
                {local.tools.length === 0 ? (
                  <p className="text-sm text-muted">
                    No tools. This agent can only answer from its instructions.
                  </p>
                ) : (
                  <ul className="flex flex-col divide-y divide-line-soft rounded-md border border-line">
                    {local.tools.map((t, i) => (
                      <li key={t.name} className="flex items-center gap-3 px-3 py-2">
                        <Checkbox
                          id={`tool-${t.name}`}
                          checked={t.enabled}
                          disabled={t.approval !== "approved"}
                          onChange={(e) =>
                            update({
                              tools: local.tools.map((x, j) =>
                                j === i ? { ...x, enabled: e.target.checked } : x,
                              ),
                            })
                          }
                        />
                        <label htmlFor={`tool-${t.name}`} className="min-w-0 flex-1">
                          <span className="code text-[12.5px]">{t.name}</span>
                          <span className="block text-xs text-muted">{t.description}</span>
                        </label>
                        <StatusPill tone={t.approval === "approved" ? "ok" : "warn"}>
                          {t.approval === "approved" ? "Approved" : "Needs approval"}
                        </StatusPill>
                      </li>
                    ))}
                  </ul>
                )}
              </fieldset>
              <Field label="Input schema">
                {(p) => (
                  <TextInput
                    {...p}
                    className="code text-[12.5px]"
                    value={local.input_schema}
                    onChange={(e) => update({ input_schema: e.target.value })}
                  />
                )}
              </Field>
            </fieldset>
          )}
        </Panel>
        <Panel aria-labelledby="playground">
          <PanelHeader id="playground" title="Playground" subtitle="Test runs never publish" />
          <CapabilityBoundary moduleId="runtime">
            <Playground draft={draft} dirty={dirty} />
          </CapabilityBoundary>
        </Panel>
      </div>
      <CapabilityBoundary moduleId="runtime" hideWhenMissing>
        <DraftRuns agentId={draft.agent_id} />
      </CapabilityBoundary>
      <ConfirmDialog
        open={confirmPublish}
        onOpenChange={setConfirmPublish}
        title={`Publish ${draft.name} ${draft.draft_version}?`}
        description={`Revision ${draft.revision} becomes immutable version ${draft.draft_version}. Channels can only use it after an admin approves it.`}
        confirmLabel={`Publish ${draft.draft_version}`}
        onConfirm={doPublish}
        busy={publish.isPending}
      />
      <UnsavedChangesDialog blocker={blocker} />
    </>
  );
}

function Playground({ draft, dirty }: { draft: Draft; dirty: boolean }) {
  const [target, setTarget] = useState<"draft" | "published">("draft");
  const [input, setInput] = useState(draft.saved_cases[0]?.input ?? "{}");
  const [caseId, setCaseId] = useState<string | null>(draft.saved_cases[0]?.id ?? null);
  const run = useStartRun();
  const canRun = useCan("runtime.run.create");
  const result = run.data;

  const start = () =>
    run.mutate({
      agent_id: draft.agent_id,
      target:
        target === "draft" || !draft.base_version
          ? { draft_id: draft.id, revision: draft.revision }
          : { version: draft.base_version },
      input,
    });

  return (
    <div className="flex flex-col">
      <div className="flex flex-col gap-3 p-4">
        <div className="flex flex-wrap items-center gap-2">
          <Segmented
            label="Run target"
            value={target}
            onChange={setTarget}
            items={[
              { value: "draft", label: `Draft ${draft.draft_version} · r${draft.revision}` },
              {
                value: "published",
                label: draft.base_version
                  ? `${draft.base_version} · published`
                  : "No published version",
                disabled: !draft.base_version,
              },
            ]}
          />
        </div>
        {dirty && target === "draft" ? (
          <InlineNotice tone="warn">
            Runs use the last saved revision (r{draft.revision}). Save to test your edits.
          </InlineNotice>
        ) : null}
        <Field label="Test input">
          {(p) => (
            <TextArea
              {...p}
              className="code min-h-28 text-[12.5px]"
              value={input}
              onChange={(e) => {
                setInput(e.target.value);
                setCaseId(null);
              }}
            />
          )}
        </Field>
        <div className="flex flex-wrap items-center gap-2">
          <span className="text-xs text-fg-2">Saved cases:</span>
          {draft.saved_cases.map((c) => (
            <Button
              key={c.id}
              size="sm"
              variant={caseId === c.id ? "secondary" : "ghost"}
              aria-pressed={caseId === c.id}
              onClick={() => {
                setInput(c.input);
                setCaseId(c.id);
              }}
            >
              {c.name}
            </Button>
          ))}
          <Button
            variant="primary"
            size="sm"
            className="ml-auto"
            icon={<Play aria-hidden="true" />}
            onClick={start}
            loading={run.isPending}
            disabled={!canRun}
            title={canRun ? undefined : "Your role can't start runs"}
          >
            Run
          </Button>
        </div>
      </div>
      <div className="border-t border-line p-4" aria-live="polite">
        <h3 className="mb-2 text-[12.5px] font-medium">Output</h3>
        {run.isError ? (
          <InlineNotice tone="bad">{errorMessage(run.error)}</InlineNotice>
        ) : result ? (
          result.error ? (
            <InlineNotice tone="bad">
              <span className="code">{result.error.code}</span>: {result.error.message}
            </InlineNotice>
          ) : (
            <CodeBlock label="Run output" copy>
              {result.output ?? ""}
            </CodeBlock>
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
            <span className="code text-fg">{result.version_label}</span>
          </RunFact>
          <RunFact label="Mode">
            <span className="inline-flex items-center gap-1.5 text-fg">
              {MODE_LABEL[result.mode]}{" "}
              {result.pricing_status === "simulated" ? <SimulatedTag /> : null}
            </span>
          </RunFact>
          <RunFact label="Status">
            <StatusPill tone={RUN_STATUS_TONE[result.status]}>
              {RUN_STATUS_LABEL[result.status]}
            </StatusPill>
          </RunFact>
          <RunFact label="Latency">
            <span className="num text-fg">{formatDuration(result.duration_ms)}</span>
          </RunFact>
          <RunFact label="Tokens in / out">
            <span className="num text-fg">
              {formatCount(result.input_tokens)} / {formatCount(result.output_tokens)}
            </span>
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

function RunFact({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="min-w-0">
      <div className="text-[11.5px] text-muted">{label}</div>
      <div className="truncate">{children}</div>
    </div>
  );
}

function DraftRuns({ agentId }: { agentId: string }) {
  const runs = useRuns({ agent: agentId }, 5);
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
                      {r.id}
                    </Link>
                  </TD>
                  <TD className="code text-xs">{r.version_label}</TD>
                  <TD className="hidden md:table-cell">{MODE_LABEL[r.mode]}</TD>
                  <TD>
                    <StatusPill tone={RUN_STATUS_TONE[r.status]}>
                      {RUN_STATUS_LABEL[r.status]}
                    </StatusPill>
                  </TD>
                  <TD align="right" className="num">
                    {formatDuration(r.duration_ms)}
                  </TD>
                  <TD className="hidden md:table-cell">{formatRelative(r.started_at)}</TD>
                </TR>
              ))}
            </tbody>
          </Table>
        )}
      </QueryView>
    </Panel>
  );
}
