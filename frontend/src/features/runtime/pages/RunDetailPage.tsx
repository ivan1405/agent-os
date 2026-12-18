import { Link, useParams } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { CostValue } from "@/components/domain/Cost";
import { SimulatedTag, StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { CodeBlock } from "@/components/ui/CodeBlock";
import { PageHeader } from "@/components/ui/PageHeader";
import { KeyValues, Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, InlineNotice, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";
import { usePeopleDirectory } from "@/features/identity/api";
import { useAgentNames } from "@/features/registry/api";
import { errorMessage } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatCount, formatDateTime, formatDuration } from "@/lib/format";
import {
  RUN_MODE_LABEL,
  RUN_STATUS_LABEL,
  RUN_STATUS_TONE,
  executionLabel,
  isTerminal,
  runPricing,
  useCancelRun,
  useRun,
  type Run,
} from "../api";

export function RunDetailPage() {
  const { runId = "" } = useParams();
  const run = useRun(runId);
  return (
    <PageFrame title={`Run ${runId}`} crumb={runId.slice(0, 12)}>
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

const tokens = (n: number | null | undefined) =>
  n === null || n === undefined ? "—" : formatCount(n);

function RunView({ run }: { run: Run }) {
  const names = useAgentNames();
  const people = usePeopleDirectory();
  const cancel = useCancelRun();
  const canCancel = useCan("runtime.run.cancel");
  const toast = useToast();
  const agentName = names.data?.get(run.agent_id) ?? "Agent";
  const t = run.usage.tokens;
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
              {agentName}
            </Link>{" "}
            · <span className="code">v{run.agent_version}</span> · {RUN_MODE_LABEL[run.mode]} ·
            created {formatDateTime(run.created_at)} UTC by {people(run.created_by)}
          </>
        }
        actions={
          canCancel && !isTerminal(run.status) ? (
            <Button
              variant="danger"
              loading={cancel.isPending}
              onClick={() =>
                cancel.mutate(run.id, {
                  onSuccess: () => toast.success("Cancellation requested."),
                  onError: (e) => toast.error(errorMessage(e)),
                })
              }
            >
              Cancel run
            </Button>
          ) : null
        }
      />
      <div className="grid gap-4 lg:grid-cols-[340px_minmax(0,1fr)]">
        <Panel className="p-4" aria-labelledby="run-facts">
          <h2 id="run-facts" className="mb-3 text-[14px] font-semibold">
            What ran
          </h2>
          <KeyValues
            items={[
              { label: "Version", value: <span className="code">v{run.agent_version}</span> },
              {
                label: "Digest",
                value: <span className="code text-xs break-all">{run.execution.digest}</span>,
              },
              {
                label: "Model",
                value: (
                  <span className="inline-flex flex-wrap items-center gap-1.5">
                    <span className="code">{executionLabel(run.execution)}</span>
                    {run.execution.simulated ? <SimulatedTag /> : null}
                  </span>
                ),
              },
              { label: "Mode", value: RUN_MODE_LABEL[run.mode] },
              {
                label: "Latency",
                value: <span className="num">{formatDuration(run.latency_ms ?? null)}</span>,
              },
              {
                label: "Tokens in / out",
                value: (
                  <span className="num">
                    {tokens(t.input_uncached)} / {tokens(t.output)}
                  </span>
                ),
              },
              {
                label: "Cache read / write",
                value: (
                  <span className="num">
                    {tokens(t.cache_read)} / {tokens(t.cache_write)}
                  </span>
                ),
              },
              { label: "Tool calls", value: <span className="num">{run.tool_call_count}</span> },
              {
                label: "Estimated cost",
                value: (
                  <CostValue
                    cost={run.usage.estimated_cost}
                    currency={run.usage.currency}
                    status={runPricing(run)}
                    precise
                    unmeteredLabel={
                      run.usage.pricing_status === "missing_rate"
                        ? "No rate for this model"
                        : run.execution.simulated
                          ? "None (simulated)"
                          : "Unpriced"
                    }
                  />
                ),
              },
              {
                label: "Rate table",
                value: <span className="code">{run.execution.rate_version ?? "—"}</span>,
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
                  {run.output.text}
                </CodeBlock>
              ) : (
                <p className="text-sm text-muted">
                  {isTerminal(run.status) ? "No output was recorded." : "Still running."}
                </p>
              )}
            </div>
          </Panel>
          <Panel aria-labelledby="run-input">
            <PanelHeader id="run-input" title="Input" />
            <div className="p-4">
              <CodeBlock label="Run input" copy>
                {JSON.stringify(run.input, null, 2)}
              </CodeBlock>
            </div>
          </Panel>
          <Panel aria-labelledby="run-steps">
            <PanelHeader id="run-steps" title="Steps" subtitle="Tool arguments are not stored" />
            {run.steps.length === 0 ? (
              <EmptyState title="No steps recorded" compact />
            ) : (
              <Table label="Run steps">
                <thead>
                  <tr>
                    <TH>Step</TH>
                    <TH>Name</TH>
                    <TH>Status</TH>
                    <TH align="right">Duration</TH>
                    <TH className="hidden md:table-cell">Started (UTC)</TH>
                  </tr>
                </thead>
                <tbody>
                  {run.steps.map((s) => (
                    <TR key={s.seq}>
                      <TD>
                        {s.seq}. {s.kind === "model" ? "Model call" : "Tool call"}
                      </TD>
                      <TD className="code text-xs">
                        {s.kind === "model" ? `${s.provider ?? ""}/${s.model ?? ""}` : s.tool_id}
                      </TD>
                      <TD>
                        <StatusPill
                          tone={
                            s.status === "completed"
                              ? "ok"
                              : s.status === "failed"
                                ? "bad"
                                : "neutral"
                          }
                        >
                          {s.status}
                        </StatusPill>
                      </TD>
                      <TD align="right" className="num">
                        {formatDuration(s.latency_ms ?? null)}
                      </TD>
                      <TD className="hidden md:table-cell">
                        {s.started_at ? formatDateTime(s.started_at) : "—"}
                      </TD>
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
