import { RefreshCw, RotateCcw } from "lucide-react";
import { PageFrame } from "@/app/shell/PageFrame";
import { CostValue } from "@/components/domain/Cost";
import { StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { FreshnessLine } from "@/components/ui/Freshness";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { Panel, PanelHeader } from "@/components/ui/Panel";
import { ProgressBar } from "@/components/ui/Progress";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, LoadingState, PartialDataBanner } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { Tabs } from "@/components/ui/Tabs";
import { useToast } from "@/components/ui/Toast";
import { errorMessage } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatCount, formatDateTime, formatRelative } from "@/lib/format";
import { useCursor, useSearchState } from "@/lib/hooks/useSearchState";
import {
  SOURCE_KIND_LABEL,
  useImportedSessions,
  useRetryError,
  useSources,
  useSyncSource,
  type IngestionSource,
  type SourceStatus,
} from "../api";

const STATUS: Record<SourceStatus, { label: string; tone: "ok" | "warn" | "bad" | "neutral" }> = {
  idle: { label: "Up to date", tone: "ok" },
  syncing: { label: "Syncing", tone: "warn" },
  error: { label: "Failing", tone: "bad" },
  paused: { label: "Paused", tone: "neutral" },
};

const DEFAULTS: Record<"source", string> = { source: "" };

export function IngestionPage() {
  const sources = useSources();
  const canSync = useCan("ingestion.imports.run");
  const sync = useSyncSource();
  const toast = useToast();
  const anySyncing = sources.data?.items.some((s) => s.status === "syncing") ?? false;

  return (
    <PageFrame title="Ingestion">
      <PageHeader
        title="Ingestion"
        description="Imports Claude Code and Codex sessions from this machine, read-only. Prompts and raw file paths are never stored."
        actions={
          canSync && sources.data ? (
            <Button
              variant="primary"
              icon={<RefreshCw aria-hidden="true" />}
              loading={sync.isPending || anySyncing}
              onClick={async () => {
                try {
                  for (const s of sources.data.items)
                    if (s.status !== "paused" && s.status !== "syncing")
                      await sync.mutateAsync(s.id);
                  toast.success("Sync started for all active sources.");
                } catch (e) {
                  toast.error(errorMessage(e));
                }
              }}
            >
              {anySyncing ? "Syncing…" : "Sync now"}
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
              Mount a Claude Code or Codex folder into the ingestion service to start.
            </EmptyState>
          </Panel>
        }
      >
        {(data) => (
          <>
            <PartialDataBanner freshness={data.freshness} />
            <div className="grid gap-4 xl:grid-cols-2">
              {data.items.map((source) => (
                <SourceCard key={source.id} source={source} canSync={canSync} />
              ))}
            </div>
            <FreshnessLine freshness={data.freshness} />
          </>
        )}
      </QueryView>
      <SessionsPanel />
    </PageFrame>
  );
}

function SourceCard({ source, canSync }: { source: IngestionSource; canSync: boolean }) {
  const sync = useSyncSource();
  const retry = useRetryError();
  const toast = useToast();
  const status = STATUS[source.status];
  const counts: [string, number][] = [
    ["Projects", source.counts.projects],
    ["Sessions", source.counts.sessions],
    ["Messages", source.counts.messages],
    ["Usage records", source.counts.usage_records],
    ["Skipped", source.counts.skipped],
  ];
  return (
    <Panel aria-labelledby={`source-${source.id}`}>
      <PanelHeader
        id={`source-${source.id}`}
        title={source.name}
        subtitle={<StatusPill tone={status.tone}>{status.label}</StatusPill>}
        actions={
          canSync && source.status !== "paused" ? (
            <Button
              size="sm"
              icon={<RefreshCw aria-hidden="true" />}
              disabled={source.status === "syncing"}
              loading={sync.isPending}
              onClick={() =>
                sync.mutate(source.id, {
                  onSuccess: () => toast.success(`Syncing ${source.name}.`),
                  onError: (e) => toast.error(errorMessage(e)),
                })
              }
            >
              Sync<span className="sr-only"> {source.name}</span>
            </Button>
          ) : null
        }
      />
      <div className="flex flex-col gap-4 p-4">
        <p className="text-[12.5px] text-fg-2">
          Last sync {source.last_sync_at ? formatRelative(source.last_sync_at) : "never"}
          {source.next_sync_at
            ? ` · next ${formatRelative(source.next_sync_at)}`
            : source.status === "paused"
              ? " · automatic sync paused"
              : ""}
          {" · parser "}
          <span className="code">{source.parser_revision}</span>
        </p>
        {source.progress ? (
          <div aria-live="polite">
            <div className="mb-1 flex text-xs text-fg-2">
              <span>Processing files</span>
              <span className="num ml-auto">
                {formatCount(source.progress.processed)} / {formatCount(source.progress.total)}
              </span>
            </div>
            <ProgressBar
              value={source.progress.processed}
              max={source.progress.total}
              label={`${source.name} sync progress`}
              hot
            />
          </div>
        ) : null}
        <dl className="grid grid-cols-3 gap-3 sm:grid-cols-5">
          {counts.map(([label, value]) => (
            <div key={label}>
              <dt className="text-xs text-muted">{label}</dt>
              <dd className="num text-lg font-semibold">{formatCount(value)}</dd>
            </div>
          ))}
        </dl>
        {source.errors.length ? (
          <section aria-label={`${source.name} errors`}>
            <h3 className="mb-2 text-[12.5px] font-medium">
              {source.errors.length} {source.errors.length === 1 ? "item needs" : "items need"}{" "}
              attention
            </h3>
            <ul className="flex flex-col gap-2">
              {source.errors.map((err) => (
                <li
                  key={err.id}
                  className="rounded-md border border-bad-line bg-bad-bg/40 px-3 py-2.5 text-sm"
                >
                  <div className="flex flex-wrap items-start gap-2">
                    <div className="min-w-0 flex-1">
                      <p className="font-medium text-fg">{err.message}</p>
                      <p className="mt-0.5 text-xs text-fg-2">
                        <span className="code">{err.code}</span> · {err.item} ·{" "}
                        {formatRelative(err.occurred_at)}
                      </p>
                      <p className="mt-1 text-xs text-fg-2">{err.hint}</p>
                    </div>
                    {canSync && err.retryable ? (
                      <Button
                        size="sm"
                        icon={<RotateCcw aria-hidden="true" />}
                        loading={retry.isPending && retry.variables?.errorId === err.id}
                        onClick={() =>
                          retry.mutate(
                            { sourceId: source.id, errorId: err.id },
                            {
                              onSuccess: () => toast.success("Retried. The item was imported."),
                              onError: (e) => toast.error(errorMessage(e)),
                            },
                          )
                        }
                      >
                        Retry
                      </Button>
                    ) : null}
                  </div>
                </li>
              ))}
            </ul>
          </section>
        ) : (
          <p className="text-sm text-fg-2">No errors.</p>
        )}
      </div>
    </Panel>
  );
}

function SessionsPanel() {
  const [s, set] = useSearchState(DEFAULTS);
  const { cursor, hasPrevious, next, previous } = useCursor();
  const sessions = useImportedSessions(s.source, cursor);
  return (
    <Panel aria-labelledby="imported-sessions">
      <PanelHeader id="imported-sessions" title="Imported sessions" subtitle="Metadata only" />
      <div className="px-4 pt-1">
        <Tabs
          label="Session source"
          value={s.source || "all"}
          onValueChange={(v) => set({ source: v === "all" ? "" : v })}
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
                  <TH>Source</TH>
                  <TH>Project</TH>
                  <TH className="hidden md:table-cell">Model</TH>
                  <TH align="right" className="hidden md:table-cell">
                    Messages
                  </TH>
                  <TH align="right" className="hidden lg:table-cell">
                    Tokens
                  </TH>
                  <TH align="right">Est. cost</TH>
                </tr>
              </thead>
              <tbody>
                {data.items.map((x) => (
                  <TR key={x.id}>
                    <TD className="whitespace-nowrap">{formatDateTime(x.started_at)}</TD>
                    <TD>{SOURCE_KIND_LABEL[x.source]}</TD>
                    <TD className="code text-xs">{x.project}</TD>
                    <TD className="code hidden text-xs md:table-cell">{x.model}</TD>
                    <TD align="right" className="num hidden md:table-cell">
                      {formatCount(x.messages)}
                    </TD>
                    <TD align="right" className="num hidden lg:table-cell">
                      {formatCount(x.tokens)}
                    </TD>
                    <TD align="right">
                      <CostValue
                        cost={x.cost}
                        status={x.pricing_status}
                        precise
                        unmeteredLabel="Unpriced"
                      />
                    </TD>
                  </TR>
                ))}
              </tbody>
            </Table>
            <Pagination
              summary={
                data.total !== undefined ? `${formatCount(data.total)} sessions` : "Sessions"
              }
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
