import { Link, useParams } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { CostValue } from "@/components/domain/Cost";
import { SimulatedTag, StatusPill } from "@/components/ui/Badge";
import { CodeBlock } from "@/components/ui/CodeBlock";
import { PageHeader } from "@/components/ui/PageHeader";
import { KeyValues, Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, InlineNotice, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { formatCount, formatDateTime, formatDuration } from "@/lib/format";
import { MODE_LABEL, RUN_STATUS_LABEL, RUN_STATUS_TONE, useRun, type RunDetail } from "../api";

export function RunDetailPage() {
  const { runId = "" } = useParams();
  const run = useRun(runId);
  return (
    <PageFrame title={`Run ${runId}`} crumb={runId}>
      <QueryView
        query={run}
        moduleName="Runtime"
        loading={<LoadingState label="Loading run" rows={6} />}
      >
        {(r) => <RunView run={r} />}
      </QueryView>
    </PageFrame>
  );
}

function RunView({ run }: { run: RunDetail }) {
  return (
    <>
      <PageHeader
        title={<span className="code">{run.id}</span>}
        meta={
          <StatusPill tone={RUN_STATUS_TONE[run.status]}>{RUN_STATUS_LABEL[run.status]}</StatusPill>
        }
        description={
          <>
            <Link to={`/registry/${run.agent_id}`} className="text-accent-text hover:underline">
              {run.agent_name}
            </Link>{" "}
            · <span className="code">{run.version_label}</span> · started{" "}
            {formatDateTime(run.started_at)} UTC
          </>
        }
      />
      <div className="grid gap-4 lg:grid-cols-[340px_minmax(0,1fr)]">
        <Panel className="p-4" aria-labelledby="run-facts">
          <h2 id="run-facts" className="mb-3 text-[14px] font-semibold">
            What ran
          </h2>
          <KeyValues
            items={[
              { label: "Version", value: <span className="code">{run.version_label}</span> },
              ...(run.digest
                ? [
                    {
                      label: "Digest",
                      value: <span className="code text-xs break-all">{run.digest}</span>,
                    },
                  ]
                : []),
              {
                label: "Mode",
                value: (
                  <span className="inline-flex flex-wrap items-center gap-1.5">
                    {MODE_LABEL[run.mode]} {run.mode === "deterministic" ? <SimulatedTag /> : null}
                  </span>
                ),
              },
              { label: "Model", value: <span className="code">{run.model}</span> },
              { label: "Channel", value: run.channel },
              {
                label: "Duration",
                value: <span className="num">{formatDuration(run.duration_ms)}</span>,
              },
              {
                label: "Tokens in / out",
                value: (
                  <span className="num">
                    {formatCount(run.input_tokens)} / {formatCount(run.output_tokens)}
                  </span>
                ),
              },
              { label: "Tool calls", value: <span className="num">{run.tool_calls}</span> },
              {
                label: "Estimated cost",
                value: (
                  <CostValue
                    cost={run.cost}
                    status={run.pricing_status}
                    precise
                    unmeteredLabel="Not metered"
                  />
                ),
              },
            ]}
          />
        </Panel>
        <div className="flex min-w-0 flex-col gap-4">
          <Panel aria-labelledby="run-output">
            <PanelHeader id="run-output" title="Output" />
            <div className="p-4">
              {run.error ? (
                <InlineNotice tone="bad">
                  <span className="code">{run.error.code}</span>: {run.error.message}
                </InlineNotice>
              ) : run.output ? (
                <CodeBlock label="Run output" copy>
                  {run.output}
                </CodeBlock>
              ) : (
                <p className="text-sm text-muted">
                  {run.status === "running" ? "Still running." : "No output was recorded."}
                </p>
              )}
            </div>
          </Panel>
          <Panel aria-labelledby="run-steps">
            <PanelHeader
              id="run-steps"
              title="Steps"
              subtitle="Prompts and tool arguments are not stored"
            />
            {run.steps.length === 0 ? (
              <EmptyState title="No steps recorded" compact />
            ) : (
              <Table label="Run steps">
                <thead>
                  <tr>
                    <TH>Step</TH>
                    <TH>Name</TH>
                    <TH>Status</TH>
                    <TH align="right">Start</TH>
                    <TH align="right">Duration</TH>
                    <TH className="hidden md:table-cell">Detail</TH>
                  </tr>
                </thead>
                <tbody>
                  {run.steps.map((s) => (
                    <TR key={s.id}>
                      <TD>{s.kind === "model" ? "Model call" : "Tool call"}</TD>
                      <TD className="code text-xs">{s.name}</TD>
                      <TD>
                        <StatusPill tone={s.status === "ok" ? "ok" : "bad"}>
                          {s.status === "ok" ? "OK" : "Error"}
                        </StatusPill>
                      </TD>
                      <TD align="right" className="num">
                        +{formatDuration(s.offset_ms)}
                      </TD>
                      <TD align="right" className="num">
                        {formatDuration(s.duration_ms)}
                      </TD>
                      <TD className="hidden text-fg-2 md:table-cell">{s.detail}</TD>
                    </TR>
                  ))}
                </tbody>
              </Table>
            )}
          </Panel>
        </div>
      </div>
    </>
  );
}
