import { X } from "lucide-react";
import { Link } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { CostValue } from "@/components/domain/Cost";
import { SimulatedTag, StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { FilterSelect } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { Panel } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { formatCount, formatDateTime, formatDuration } from "@/lib/format";
import { useCursor, useSearchState } from "@/lib/hooks/useSearchState";
import { MODE_LABEL, RUN_STATUS_LABEL, RUN_STATUS_TONE, useRuns, type RunStatus } from "../api";

const DEFAULTS: Record<"agent" | "status" | "mode" | "channel", string> = {
  agent: "",
  status: "",
  mode: "",
  channel: "",
};
const CHANNELS = [
  "Playground",
  "API",
  "MCP",
  "Teams",
  "Copilot",
  "ChatGPT",
  "Claude",
  "Slack",
  "Custom webhook",
];

export function RunsPage() {
  const [s, set] = useSearchState(DEFAULTS);
  const { cursor, hasPrevious, next, previous } = useCursor();
  const runs = useRuns({ ...s, cursor });
  const agentName = runs.data?.items.find((r) => r.agent_id === s.agent)?.agent_name ?? s.agent;
  const filtered = Boolean(s.agent || s.status || s.mode || s.channel);

  return (
    <PageFrame title="Runs">
      <PageHeader
        title="Runs"
        description="Every execution of a native or registered agent, with the exact version that ran."
      />
      <div role="search" aria-label="Filter runs" className="flex flex-wrap items-center gap-2">
        {s.agent ? (
          <span className="inline-flex h-[34px] items-center gap-1 rounded-md border border-accent bg-accent-soft pr-1 pl-2.5 text-sm">
            Agent: <strong className="font-medium">{agentName}</strong>
            <button
              type="button"
              aria-label="Remove agent filter"
              onClick={() => set({ agent: "" })}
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
        <FilterSelect
          label="Mode"
          value={s.mode}
          onChange={(mode) => set({ mode })}
          options={[
            { value: "live", label: "Live inference" },
            { value: "deterministic", label: "Deterministic" },
          ]}
        />
        <FilterSelect
          label="Channel"
          value={s.channel}
          onChange={(channel) => set({ channel })}
          options={CHANNELS.map((c) => ({ value: c, label: c }))}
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
                  <Button onClick={() => set({ agent: "", status: "", mode: "", channel: "" })}>
                    Clear filters
                  </Button>
                }
              />
            ) : (
              <EmptyState title="No runs yet">
                Runs appear here when an agent is called from a channel, the API or the playground.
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
                    <TH className="hidden lg:table-cell">Channel</TH>
                    <TH className="hidden md:table-cell">Mode</TH>
                    <TH>Status</TH>
                    <TH align="right">Duration</TH>
                    <TH align="right" className="hidden lg:table-cell">
                      Tokens in / out
                    </TH>
                    <TH align="right" className="hidden md:table-cell">
                      Est. cost
                    </TH>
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
                          {r.id}
                        </Link>
                      </TD>
                      <TD>
                        <Link to={`/registry/${r.agent_id}`} className="hover:underline">
                          {r.agent_name}
                        </Link>
                      </TD>
                      <TD className="code text-xs">{r.version_label}</TD>
                      <TD className="hidden lg:table-cell">{r.channel}</TD>
                      <TD className="hidden md:table-cell">
                        {r.mode === "deterministic" ? (
                          <SimulatedTag>Deterministic</SimulatedTag>
                        ) : (
                          MODE_LABEL[r.mode]
                        )}
                      </TD>
                      <TD>
                        <StatusPill tone={RUN_STATUS_TONE[r.status]}>
                          {RUN_STATUS_LABEL[r.status]}
                        </StatusPill>
                      </TD>
                      <TD align="right" className="num">
                        {formatDuration(r.duration_ms)}
                      </TD>
                      <TD align="right" className="num hidden lg:table-cell">
                        {r.input_tokens || r.output_tokens
                          ? `${formatCount(r.input_tokens)} / ${formatCount(r.output_tokens)}`
                          : "—"}
                      </TD>
                      <TD align="right" className="hidden md:table-cell">
                        <CostValue
                          cost={r.cost}
                          status={r.pricing_status}
                          precise
                          unmeteredLabel="—"
                        />
                      </TD>
                      <TD className="hidden xl:table-cell">{formatDateTime(r.started_at)}</TD>
                    </TR>
                  ))}
                </tbody>
              </Table>
              <Pagination
                summary={
                  data.total !== undefined
                    ? `${formatCount(data.total)} runs · newest first`
                    : "Newest first"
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
    </PageFrame>
  );
}
