import { ChevronDown, Power, RefreshCw, RotateCcw } from "lucide-react";
import { useState } from "react";
import { Link } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Select } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { Panel, PanelHeader } from "@/components/ui/Panel";
import { ProgressBar } from "@/components/ui/Progress";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { Tabs } from "@/components/ui/Tabs";
import { useToast } from "@/components/ui/Toast";
import { errorMessage } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatCount, formatDateTime, formatRelative } from "@/lib/format";
import { useCursor, useSearchState } from "@/lib/hooks/useSearchState";
import { useAgentNames } from "@/features/registry/api";
import {
  ERROR_ACTION,
  QUARANTINE_CODE,
  SOURCE_KIND_LABEL,
  SOURCE_STATE,
  isBusy,
  useIngestedSessions,
  useProjects,
  useQuarantine,
  useSetProjectMapping,
  useSources,
  useStartImport,
  useUpdateSource,
  type ImportMode,
  type Source,
} from "../api";

const DEFAULTS: Record<"kind" | "mapped", string> = { kind: "", mapped: "" };
type Names = Map<string, string> | undefined;

export function IngestionPage() {
  const sources = useSources();
  const canRun = useCan("ingestion.imports.run");
  const names = useAgentNames(useCan("registry.agents.read"));
  const start = useStartImport();
  const toast = useToast();
  const items = sources.data?.items ?? [];
  const busy = items.some(isBusy);
  const ready = items.filter((s) => s.enabled && s.kind !== "normalized_batch" && !isBusy(s));

  return (
    <PageFrame title="Ingestion">
      <PageHeader
        title="Ingestion"
        description="Imports Claude Code and Codex sessions from this machine, read-only. Prompts and raw file paths are never stored."
        actions={
          canRun && sources.data ? (
            <Button
              variant="primary"
              icon={<RefreshCw aria-hidden="true" />}
              loading={start.isPending || busy}
              disabled={!ready.length && !busy}
              onClick={async () => {
                try {
                  for (const s of ready)
                    await start.mutateAsync({ sourceId: s.id, mode: "incremental" });
                  toast.success("Import started for all enabled sources.");
                } catch (e) {
                  toast.error(errorMessage(e));
                }
              }}
            >
              {busy ? "Importing…" : "Import now"}
            </Button>
          ) : null
        }
      />
      <QueryView
        query={sources}
        moduleName="Ingestion"
        loading={<LoadingState label="Loading sources" rows={4} />}
        isEmpty={(d) => d.items.length === 0}
        empty={
          <Panel>
            <EmptyState title="No sources configured">
              Mount a Claude Code or Codex folder into the ingestion service, then add it as a
              source.
            </EmptyState>
          </Panel>
        }
      >
        {(data) => (
          <div className="grid gap-4 xl:grid-cols-2">
            {data.items.map((source) => (
              <SourceCard key={source.id} source={source} canRun={canRun} />
            ))}
          </div>
        )}
      </QueryView>
      <SessionsPanel names={names.data} />
      <ProjectsPanel names={names.data} />
    </PageFrame>
  );
}

function SourceCard({ source, canRun }: { source: Source; canRun: boolean }) {
  const start = useStartImport();
  const update = useUpdateSource();
  const canManage = useCan("ingestion.sources.manage");
  const toast = useToast();
  const [showQuarantine, setShowQuarantine] = useState(false);
  const st = source.status;
  const state = SOURCE_STATE[st.state];
  const run = st.last_run;
  const busy = isBusy(source);
  const runImport = (mode: ImportMode) =>
    start.mutate(
      { sourceId: source.id, mode },
      {
        onSuccess: () => toast.success(`Import queued for ${source.name}.`),
        onError: (e) => toast.error(errorMessage(e)),
      },
    );
  const counts: [string, number][] = [
    ["Accepted", st.totals.accepted],
    ["Duplicates", st.totals.duplicate],
    ["Skipped", st.totals.skipped],
    ["Failed", st.totals.failed],
    ["Quarantined", st.quarantined ?? 0],
    ["Files tracked", st.files_tracked],
  ];
  return (
    <Panel aria-labelledby={`source-${source.id}`}>
      <PanelHeader
        id={`source-${source.id}`}
        title={source.name}
        subtitle={<StatusPill tone={state.tone}>{state.label}</StatusPill>}
        actions={
          <div className="flex gap-1.5">
            {canManage ? (
              <Button
                size="sm"
                variant="ghost"
                icon={<Power aria-hidden="true" />}
                loading={update.isPending}
                disabled={busy}
                onClick={() =>
                  update.mutate(
                    { id: source.id, enabled: !source.enabled },
                    {
                      onSuccess: (s) =>
                        toast.success(`${s.name} ${s.enabled ? "enabled" : "disabled"}.`),
                      onError: (e) => toast.error(errorMessage(e)),
                    },
                  )
                }
              >
                {source.enabled ? "Disable" : "Enable"}
                <span className="sr-only"> {source.name}</span>
              </Button>
            ) : null}
            {canRun && source.enabled ? (
              <Button
                size="sm"
                icon={<RefreshCw aria-hidden="true" />}
                disabled={busy}
                loading={start.isPending}
                onClick={() => runImport("incremental")}
              >
                Import<span className="sr-only"> {source.name}</span>
              </Button>
            ) : null}
          </div>
        }
      />
      <div className="flex flex-col gap-4 p-4">
        <p className="text-[12.5px] text-fg-2">
          {SOURCE_KIND_LABEL[source.kind]}
          {source.root ? (
            <>
              {" · folder "}
              <span className="code">{source.root}</span>
            </>
          ) : null}
          {" · last import "}
          {st.last_sync_at ? formatRelative(st.last_sync_at) : "never"}
          {st.next_poll_at
            ? ` · next ${formatRelative(st.next_poll_at)}`
            : source.enabled
              ? " · automatic import off"
              : ""}
        </p>
        {run && (run.status === "queued" || run.status === "running") ? (
          <div aria-live="polite">
            <div className="mb-1 flex text-xs text-fg-2">
              <span>{run.status === "queued" ? "Queued" : "Reading files"}</span>
              <span className="num ml-auto">
                {formatCount(run.files.read)} / {formatCount(run.files.seen)} files
              </span>
            </div>
            <ProgressBar
              value={run.files.read}
              max={Math.max(1, run.files.seen)}
              label={`${source.name} import progress`}
              hot
            />
          </div>
        ) : run ? (
          <p className="text-xs text-fg-2">
            Last import ({run.mode}) {run.status} · {formatCount(run.counts.accepted)} accepted ·{" "}
            {formatCount(run.usage_recorded)} usage records
            {run.finished_at ? ` · ${formatRelative(run.finished_at)}` : ""}
          </p>
        ) : null}
        <dl className="grid grid-cols-3 gap-3 sm:grid-cols-6">
          {counts.map(([label, value]) => (
            <div key={label}>
              <dt className="text-xs text-muted">{label}</dt>
              <dd className="num text-lg font-semibold">{formatCount(value)}</dd>
            </div>
          ))}
        </dl>
        {st.error ? (
          <section
            aria-label={`${source.name} error`}
            className="rounded-md border border-bad-line bg-bad-bg/40 px-3 py-2.5 text-sm"
          >
            <div className="flex flex-wrap items-start gap-2">
              <div className="min-w-0 flex-1">
                <p className="font-medium text-fg">{st.error.message}</p>
                <p className="mt-0.5 text-xs text-fg-2">
                  <span className="code">{st.error.code}</span>
                  {st.error.files ? ` · ${formatCount(st.error.files)} files` : ""}
                </p>
                <p className="mt-1 text-xs text-fg-2">{ERROR_ACTION[st.error.action]}</p>
              </div>
              {canRun && source.enabled && st.error.action !== "contact_operator" ? (
                <Button
                  size="sm"
                  icon={<RotateCcw aria-hidden="true" />}
                  disabled={busy}
                  loading={start.isPending}
                  onClick={() => runImport("retry")}
                >
                  Retry<span className="sr-only"> {source.name}</span>
                </Button>
              ) : null}
            </div>
          </section>
        ) : (
          <p className="text-sm text-fg-2">No errors.</p>
        )}
        {st.quarantined ? (
          <div>
            <Button
              size="sm"
              variant="ghost"
              icon={<ChevronDown aria-hidden="true" />}
              aria-expanded={showQuarantine}
              onClick={() => setShowQuarantine(!showQuarantine)}
            >
              {showQuarantine ? "Hide" : "Show"} {formatCount(st.quarantined)} quarantined{" "}
              {st.quarantined === 1 ? "line" : "lines"}
            </Button>
            {showQuarantine ? <QuarantineList source={source} /> : null}
          </div>
        ) : null}
      </div>
    </Panel>
  );
}

function QuarantineList({ source }: { source: Source }) {
  const entries = useQuarantine(source.id, true);
  return (
    <QueryView
      query={entries}
      moduleName="Ingestion"
      compact
      loading={<LoadingState rows={2} />}
      isEmpty={(d) => d.items.length === 0}
      empty={<EmptyState title="Nothing quarantined" compact />}
    >
      {(data) => (
        <ul aria-label={`${source.name} quarantined lines`} className="mt-2 flex flex-col gap-2">
          {data.items.map((q) => (
            <li key={q.id} className="rounded-md border border-line px-3 py-2 text-sm">
              <p className="font-medium">{QUARANTINE_CODE[q.code]}</p>
              <p className="mt-0.5 text-xs text-fg-2">
                {q.detail} · line {formatCount(q.line)} · first seen{" "}
                {formatRelative(q.first_seen_at)}
              </p>
            </li>
          ))}
        </ul>
      )}
    </QueryView>
  );
}

function SessionsPanel({ names }: { names: Names }) {
  const [s, set] = useSearchState(DEFAULTS);
  const { cursor, hasPrevious, next, previous } = useCursor();
  const sessions = useIngestedSessions(s, cursor);
  return (
    <Panel aria-labelledby="imported-sessions">
      <PanelHeader id="imported-sessions" title="Imported sessions" subtitle="Metadata only" />
      <div className="px-4 pt-1">
        <Tabs
          label="Session source"
          value={s.kind || "all"}
          onValueChange={(v) => set({ kind: v === "all" ? "" : v })}
          items={[
            { value: "all", label: "All" },
            { value: "claude_code", label: "Claude Code" },
            { value: "codex", label: "Codex" },
          ]}
        />
      </div>
      <QueryView
        query={sessions}
        moduleName="Ingestion"
        compact
        loading={<LoadingState rows={5} />}
        isEmpty={(d) => d.items.length === 0}
        empty={<EmptyState title="No sessions imported yet" compact />}
      >
        {(data) => (
          <>
            <Table label="Imported sessions">
              <thead>
                <tr>
                  <TH>Started (UTC)</TH>
                  <TH>Tool</TH>
                  <TH>Project</TH>
                  <TH className="hidden md:table-cell">Agent</TH>
                  <TH className="hidden lg:table-cell">Models</TH>
                  <TH align="right" className="hidden md:table-cell">
                    Messages
                  </TH>
                  <TH align="right" className="hidden lg:table-cell">
                    Tool calls
                  </TH>
                </tr>
              </thead>
              <tbody>
                {data.items.map((x) => (
                  <TR key={x.id}>
                    <TD className="whitespace-nowrap">
                      {x.started_at ? formatDateTime(x.started_at) : "—"}
                    </TD>
                    <TD>{SOURCE_KIND_LABEL[x.kind]}</TD>
                    <TD className="code text-xs">{x.project_label ?? "—"}</TD>
                    <TD className="hidden md:table-cell">
                      {x.agent_id ? (
                        <Link to={`/registry/${x.agent_id}`} className="hover:underline">
                          {names?.get(x.agent_id) ?? "Agent"}
                        </Link>
                      ) : (
                        <span className="text-muted">Unmapped</span>
                      )}
                    </TD>
                    <TD className="code hidden text-xs lg:table-cell">{x.models.join(", ")}</TD>
                    <TD align="right" className="num hidden md:table-cell">
                      {formatCount(x.message_count)}
                    </TD>
                    <TD align="right" className="num hidden lg:table-cell">
                      {formatCount(x.tool_call_count)}
                    </TD>
                  </TR>
                ))}
              </tbody>
            </Table>
            <Pagination
              summary="Sessions, newest first"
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

function ProjectsPanel({ names }: { names: Names }) {
  const [cursor, setCursor] = useState<string | null>(null);
  const [history, setHistory] = useState<(string | null)[]>([]);
  const projects = useProjects(cursor);
  const canMap = useCan("ingestion.mappings.manage");
  const mapping = useSetProjectMapping();
  const toast = useToast();
  const agents = [...(names ?? [])].sort((a, b) => a[1].localeCompare(b[1]));
  return (
    <Panel aria-labelledby="ingested-projects">
      <PanelHeader
        id="ingested-projects"
        title="Projects"
        subtitle="Map a project to an agent to attribute its sessions and cost"
      />
      <QueryView
        query={projects}
        moduleName="Ingestion"
        compact
        loading={<LoadingState rows={4} />}
        isEmpty={(d) => d.items.length === 0}
        empty={<EmptyState title="No projects yet" compact />}
      >
        {(data) => (
          <>
            <Table label="Projects">
              <thead>
                <tr>
                  <TH>Project</TH>
                  <TH>Tool</TH>
                  <TH align="right">Sessions</TH>
                  <TH>Agent</TH>
                </tr>
              </thead>
              <tbody>
                {data.items.map((p) => (
                  <TR key={p.project_key}>
                    <TD className="code text-xs">{p.alias ?? p.label}</TD>
                    <TD>{SOURCE_KIND_LABEL[p.kind]}</TD>
                    <TD align="right" className="num">
                      {formatCount(p.session_count)}
                    </TD>
                    <TD>
                      {canMap ? (
                        <Select
                          aria-label={`Agent for ${p.alias ?? p.label}`}
                          value={p.agent_id ?? ""}
                          disabled={mapping.isPending}
                          onChange={(e) =>
                            mapping.mutate(
                              { projectKey: p.project_key, agentId: e.target.value || null },
                              {
                                onSuccess: () => toast.success("Mapping saved."),
                                onError: (err) => toast.error(errorMessage(err)),
                              },
                            )
                          }
                        >
                          <option value="">Unmapped</option>
                          {agents.map(([id, name]) => (
                            <option key={id} value={id}>
                              {name}
                            </option>
                          ))}
                        </Select>
                      ) : p.agent_id ? (
                        (names?.get(p.agent_id) ?? "Agent")
                      ) : (
                        <span className="text-muted">Unmapped</span>
                      )}
                    </TD>
                  </TR>
                ))}
              </tbody>
            </Table>
            <Pagination
              summary="Projects"
              hasPrevious={history.length > 0}
              nextCursor={data.next_cursor}
              onPrevious={() => {
                setCursor(history.at(-1) ?? null);
                setHistory(history.slice(0, -1));
              }}
              onNext={() => {
                setHistory([...history, cursor]);
                setCursor(data.next_cursor);
              }}
            />
          </>
        )}
      </QueryView>
    </Panel>
  );
}
