import { ExternalLink, PencilRuler } from "lucide-react";
import { Link, useParams } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { AgentStatusPill, SourceLabel } from "@/components/domain/Agent";
import { CapabilityBoundary } from "@/components/domain/CapabilityBoundary";
import { CostValue } from "@/components/domain/Cost";
import { Person } from "@/components/ui/Avatar";
import { Chip, SimulatedTag, StatusPill } from "@/components/ui/Badge";
import { ButtonLink } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";
import { KeyValues, Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { useCan, useModuleState } from "@/lib/capabilities/CapabilitiesProvider";
import {
  formatCount,
  formatDate,
  formatDateTime,
  formatDuration,
  formatRelative,
} from "@/lib/format";
import { MODE_LABEL, OUTCOME, useDatasets, useEvalRuns } from "@/features/evaluations/api";
import { RUN_STATUS_LABEL, RUN_STATUS_TONE, useRuns } from "@/features/runtime/api";
import { PROTOCOL_LABEL, useAgent, type AgentDetail } from "../api";

export function AgentDetailPage() {
  const { agentId = "" } = useParams();
  const agent = useAgent(agentId);
  return (
    <PageFrame title={agent.data?.name ?? "Agent"} crumb={agent.data?.name}>
      <QueryView
        query={agent}
        moduleName="Registry"
        loading={<LoadingState label="Loading agent" rows={6} />}
      >
        {(a) => <AgentDetailView agent={a} />}
      </QueryView>
    </PageFrame>
  );
}

function AgentDetailView({ agent }: { agent: AgentDetail }) {
  const studio = useModuleState("studio");
  const canEdit = useCan("studio.draft.write");
  const finops = useModuleState("finops");
  return (
    <>
      <PageHeader
        title={agent.name}
        meta={
          <>
            <AgentStatusPill status={agent.status} />
            <SourceLabel source={agent.source} protocol={agent.protocol} />
          </>
        }
        description={agent.description}
        actions={
          agent.draft_id && studio === "available" && canEdit ? (
            <ButtonLink
              to={`/studio/${agent.draft_id}`}
              variant="primary"
              icon={<PencilRuler aria-hidden="true" />}
            >
              Open in Studio
            </ButtonLink>
          ) : null
        }
      />
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="flex min-w-0 flex-col gap-4">
          <Panel aria-labelledby="versions">
            <PanelHeader
              id="versions"
              title="Versions"
              subtitle="Published versions are immutable"
            />
            {agent.versions.length === 0 ? (
              <EmptyState title="Not published yet" compact>
                This agent only has a draft. Publish it from Studio to create v1.
              </EmptyState>
            ) : (
              <Table label="Versions">
                <thead>
                  <tr>
                    <TH>Version</TH>
                    <TH>Status</TH>
                    <TH className="hidden md:table-cell">Digest</TH>
                    <TH>Published</TH>
                    <TH className="hidden md:table-cell">By</TH>
                  </tr>
                </thead>
                <tbody>
                  {agent.versions.map((v) => (
                    <TR key={v.version}>
                      <TD className="code">{v.version}</TD>
                      <TD>
                        <StatusPill tone={v.status === "published" ? "ok" : "neutral"}>
                          {v.status === "published"
                            ? "Current"
                            : v.status === "withdrawn"
                              ? "Withdrawn"
                              : "Superseded"}
                        </StatusPill>
                      </TD>
                      <TD className="code hidden text-xs text-fg-2 md:table-cell">{v.digest}</TD>
                      <TD>{formatDate(v.published_at)}</TD>
                      <TD className="hidden md:table-cell">{v.published_by}</TD>
                    </TR>
                  ))}
                </tbody>
              </Table>
            )}
          </Panel>
          <Panel aria-labelledby="recent-runs">
            <PanelHeader
              id="recent-runs"
              title="Recent runs"
              actions={
                <Link
                  to={`/runs?agent=${agent.id}`}
                  className="text-sm text-accent-text hover:underline"
                >
                  All runs
                </Link>
              }
            />
            <CapabilityBoundary moduleId="runtime">
              <RecentRuns agentId={agent.id} />
            </CapabilityBoundary>
          </Panel>
          <Panel aria-labelledby="evaluations">
            <PanelHeader id="evaluations" title="Evaluations" />
            <CapabilityBoundary moduleId="evaluations">
              <AgentEvaluations agentId={agent.id} />
            </CapabilityBoundary>
          </Panel>
        </div>
        <div className="flex min-w-0 flex-col gap-4">
          <Panel aria-labelledby="overview" className="p-4">
            <h2 id="overview" className="mb-3 text-[14px] font-semibold">
              Overview
            </h2>
            <KeyValues
              items={[
                {
                  label: "Owner",
                  value: <Person name={agent.owner.name} detail={agent.owner.team} />,
                },
                {
                  label: "Latest version",
                  value: <span className="code">{agent.latest_version ?? "Draft"}</span>,
                },
                {
                  label: "Provider",
                  value: agent.provider ?? <span className="text-muted">Remote</span>,
                },
                ...(agent.protocol
                  ? [{ label: "Protocol", value: PROTOCOL_LABEL[agent.protocol] }]
                  : []),
                ...(agent.endpoint_url
                  ? [
                      {
                        label: "Endpoint",
                        value: <span className="code text-xs break-all">{agent.endpoint_url}</span>,
                      },
                    ]
                  : []),
                ...(agent.card_url
                  ? [
                      {
                        label: "Agent Card",
                        value: (
                          <a
                            href={agent.card_url}
                            target="_blank"
                            rel="noreferrer"
                            className="inline-flex items-center gap-1 text-accent-text hover:underline"
                          >
                            View card <ExternalLink aria-hidden="true" className="size-3.5" />
                            <span className="sr-only">(opens in a new tab)</span>
                          </a>
                        ),
                      },
                    ]
                  : []),
                { label: "Registered", value: formatDate(agent.created_at) },
                { label: "Updated", value: formatRelative(agent.updated_at) },
              ]}
            />
            {agent.tags.length ? (
              <div className="mt-3 flex flex-wrap gap-1">
                {agent.tags.map((t) => (
                  <Chip key={t}>{t}</Chip>
                ))}
              </div>
            ) : null}
          </Panel>
          <Panel aria-labelledby="approved-channels">
            <PanelHeader id="approved-channels" title="Approved channels" />
            {agent.approvals.length === 0 ? (
              <EmptyState title="Not approved for any channel" compact>
                Publishing to a channel requires an approval for that exact version.
              </EmptyState>
            ) : (
              <ul className="divide-y divide-line-soft">
                {agent.approvals.map((a) => (
                  <li
                    key={`${a.channel.id}-${a.version}`}
                    className="flex items-center gap-3 px-4 py-2.5 text-sm"
                  >
                    <Link to={`/channels/${a.channel.id}`} className="font-medium hover:underline">
                      {a.channel.name}
                    </Link>
                    <span className="code text-xs text-fg-2">{a.version}</span>
                    <span className="ml-auto text-xs text-muted">
                      {a.approved_by} · {formatDate(a.approved_at)}
                    </span>
                  </li>
                ))}
              </ul>
            )}
          </Panel>
          <Panel aria-labelledby="cost" className="p-4">
            <h2 id="cost" className="mb-3 text-[14px] font-semibold">
              Usage, last 30 days
            </h2>
            {agent.usage_30d ? (
              <KeyValues
                items={[
                  {
                    label: "Runs",
                    value: <span className="num">{formatCount(agent.usage_30d.runs)}</span>,
                  },
                  {
                    label: "Estimated cost",
                    value: (
                      <CostValue
                        cost={agent.usage_30d.cost}
                        status={agent.usage_30d.pricing_status}
                      />
                    ),
                  },
                  {
                    label: "Rate table",
                    value: <span className="code">{agent.usage_30d.rate_version ?? "—"}</span>,
                  },
                ]}
              />
            ) : (
              <p className="text-sm text-muted">Usage isn't available right now.</p>
            )}
            {agent.usage_30d?.pricing_status === "simulated" ? (
              <p className="mt-2 text-xs text-muted">
                <SimulatedTag /> Runs used the deterministic local provider; no real spend.
              </p>
            ) : null}
            {finops === "available" && agent.source !== "external" ? (
              <Link
                to={`/usage?agent=${agent.id}`}
                className="mt-3 inline-block text-sm text-accent-text hover:underline"
              >
                Open in Usage & cost
              </Link>
            ) : null}
          </Panel>
          {agent.tools.length || agent.skills.length ? (
            <Panel aria-labelledby="capabilities" className="p-4">
              <h2 id="capabilities" className="mb-3 text-[14px] font-semibold">
                {agent.tools.length ? "Tools" : "Skills"}
              </h2>
              <ul className="flex flex-col gap-2 text-sm">
                {agent.tools.map((t) => (
                  <li key={t.name} className="flex items-center gap-2">
                    <span className="code text-xs">{t.name}</span>
                    <StatusPill tone={t.access === "read" ? "neutral" : "warn"} className="ml-auto">
                      {t.access === "read"
                        ? "Read-only"
                        : t.access === "write"
                          ? "Writes"
                          : "External"}
                    </StatusPill>
                  </li>
                ))}
                {agent.skills.map((s) => (
                  <li key={s.id}>
                    <p className="font-medium">{s.name}</p>
                    <p className="text-xs text-muted">{s.description}</p>
                  </li>
                ))}
              </ul>
            </Panel>
          ) : null}
        </div>
      </div>
    </>
  );
}

function RecentRuns({ agentId }: { agentId: string }) {
  const runs = useRuns({ agent: agentId }, 5);
  return (
    <QueryView
      query={runs}
      moduleName="Runtime"
      compact
      loading={<LoadingState label="Loading runs" rows={3} />}
      isEmpty={(d) => d.items.length === 0}
      empty={<EmptyState title="No runs yet" compact />}
    >
      {(data) => (
        <Table label="Recent runs">
          <thead>
            <tr>
              <TH>Run</TH>
              <TH>Version</TH>
              <TH className="hidden md:table-cell">Channel</TH>
              <TH>Status</TH>
              <TH align="right">Duration</TH>
              <TH className="hidden md:table-cell">Started (UTC)</TH>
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
                <TD className="hidden md:table-cell">{r.channel}</TD>
                <TD>
                  <StatusPill tone={RUN_STATUS_TONE[r.status]}>
                    {RUN_STATUS_LABEL[r.status]}
                  </StatusPill>
                </TD>
                <TD align="right" className="num">
                  {formatDuration(r.duration_ms)}
                </TD>
                <TD className="hidden md:table-cell">{formatDateTime(r.started_at)}</TD>
              </TR>
            ))}
          </tbody>
        </Table>
      )}
    </QueryView>
  );
}

function AgentEvaluations({ agentId }: { agentId: string }) {
  const runs = useEvalRuns({ agentId }, 5);
  const datasets = useDatasets({ agentId });
  const names = new Map((datasets.data?.items ?? []).map((d) => [d.id, d.name]));
  return (
    <QueryView
      query={runs}
      moduleName="Evaluations"
      compact
      loading={<LoadingState label="Loading evaluations" rows={3} />}
      isEmpty={(d) => d.items.length === 0}
      empty={
        <EmptyState title="No evaluation runs" compact>
          Add a dataset in Evaluations to test this agent.
        </EmptyState>
      }
    >
      {(data) => (
        <Table label="Evaluation runs">
          <thead>
            <tr>
              <TH>Dataset</TH>
              <TH>Version</TH>
              <TH>Result</TH>
              <TH align="right">Passed</TH>
              <TH className="hidden md:table-cell">When</TH>
            </tr>
          </thead>
          <tbody>
            {data.items.map((r) => (
              <TR key={r.id}>
                <TD>{names.get(r.dataset_id) ?? "Dataset"}</TD>
                <TD className="code text-xs">v{r.agent_version}</TD>
                <TD>
                  <span className="inline-flex items-center gap-1.5">
                    <StatusPill tone={OUTCOME[r.outcome].tone}>
                      {OUTCOME[r.outcome].label}
                    </StatusPill>
                    <span className="text-xs text-muted">{MODE_LABEL[r.mode]}</span>
                  </span>
                </TD>
                <TD align="right" className="num">
                  {r.passed}/{r.total}
                </TD>
                <TD className="hidden md:table-cell">{formatRelative(r.created_at)}</TD>
              </TR>
            ))}
          </tbody>
        </Table>
      )}
    </QueryView>
  );
}
