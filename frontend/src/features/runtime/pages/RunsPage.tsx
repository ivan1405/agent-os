import { X } from "lucide-react";
import { Link } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { SimulatedTag, StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { FilterSelect } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { Panel } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { useAgentNames } from "@/features/registry/api";
import { formatDateTime, formatDuration } from "@/lib/format";
import { useCursor, useSearchState } from "@/lib/hooks/useSearchState";
import {
  RUN_MODE_LABEL,
  RUN_STATUS_LABEL,
  RUN_STATUS_TONE,
  executionLabel,
  useRuns,
  type RunStatus,
} from "../api";

const DEFAULTS: Record<"agent" | "version" | "status", string> = {
  agent: "",
  version: "",
  status: "",
};

export function RunsPage() {
  const [s, set] = useSearchState(DEFAULTS);
  const { cursor, hasPrevious, next, previous } = useCursor();
  const names = useAgentNames();
  const version = s.version ? Number(s.version) : null;
  const runs = useRuns({ agentId: s.agent, agentVersion: version, status: s.status, cursor });
  const name = (id: string) => names.data?.get(id) ?? `Agent ${id.slice(0, 8)}`;
  const filtered = Boolean(s.agent || s.status);

  return (
    <PageFrame title="Runs">
      <PageHeader
        title="Runs"
        description="Every execution of a native agent, with the exact version, model and mode that ran."
      />
      <div role="search" aria-label="Filter runs" className="flex flex-wrap items-center gap-2">
        {s.agent ? (
          <span className="inline-flex h-[34px] items-center gap-1 rounded-md border border-accent bg-accent-soft pr-1 pl-2.5 text-sm">
            Agent: <strong className="font-medium">{name(s.agent)}</strong>
            {version ? <span className="code text-xs">v{version}</span> : null}
            <button
              type="button"
              aria-label="Remove agent filter"
              onClick={() => set({ agent: "", version: "" })}
              className="grid size-6 place-items-center rounded-sm hover:bg-surface"
            >
              <X aria-hidden="true" className="size-3.5" />
            </button>
          </span>
        ) : null}
        <FilterSelect
          label="Status"
          value={s.status}
          onChange={(status) => set({ status })}
          options={(Object.keys(RUN_STATUS_LABEL) as RunStatus[]).map((v) => ({
            value: v,
            label: RUN_STATUS_LABEL[v],
          }))}
        />
      </div>
      <Panel aria-busy={runs.isFetching || undefined}>
        <QueryView
          query={runs}
          moduleName="Runtime"
          loading={<LoadingState label="Loading runs" rows={8} />}
          isEmpty={(d) => d.items.length === 0}
          empty={
            filtered ? (
              <EmptyState
                title="No runs match these filters"
                action={
                  <Button onClick={() => set({ agent: "", version: "", status: "" })}>
                    Clear filters
                  </Button>
                }
              />
            ) : (
              <EmptyState title="No runs yet">
                Runs appear here when an agent is called from the playground, the API, an MCP client
                or an evaluation.
              </EmptyState>
            )
          }
        >
          {(data) => (
            <>
              <Table label="Runs">
                <thead>
                  <tr>
                    <TH>Run</TH>
                    <TH>Agent</TH>
                    <TH>Version</TH>
                    <TH className="hidden md:table-cell">Mode</TH>
                    <TH className="hidden lg:table-cell">Model</TH>
                    <TH>Status</TH>
                    <TH align="right">Latency</TH>
                    <TH className="hidden xl:table-cell">Started (UTC)</TH>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((r) => (
                    <TR key={r.id}>
                      <TD>
                        <Link
                          to={`/runs/${r.id}`}
                          className="code text-xs font-medium hover:underline"
                        >
                          {r.id.slice(0, 12)}
                        </Link>
                      </TD>
                      <TD>
                        <Link to={`/registry/${r.agent_id}`} className="hover:underline">
                          {name(r.agent_id)}
                        </Link>
                      </TD>
                      <TD className="code text-xs">v{r.agent_version}</TD>
                      <TD className="hidden md:table-cell">{RUN_MODE_LABEL[r.mode]}</TD>
                      <TD className="hidden lg:table-cell">
                        <span className="inline-flex items-center gap-1.5">
                          <span className="code text-xs">{executionLabel(r.execution)}</span>
                          {r.execution.simulated ? <SimulatedTag /> : null}
                        </span>
                      </TD>
                      <TD>
                        <StatusPill tone={RUN_STATUS_TONE[r.status]}>
                          {RUN_STATUS_LABEL[r.status]}
                        </StatusPill>
                      </TD>
                      <TD align="right" className="num">
                        {formatDuration(r.latency_ms ?? null)}
                      </TD>
                      <TD className="hidden xl:table-cell">{formatDateTime(r.created_at)}</TD>
                    </TR>
                  ))}
                </tbody>
              </Table>
              <Pagination
                summary="Newest first · open a run for its tokens and estimated cost"
                hasPrevious={hasPrevious}
                nextCursor={data.next_cursor}
                onPrevious={previous}
                onNext={next}
              />
            </>
          )}
        </QueryView>
      </Panel>
    </PageFrame>
  );
}
