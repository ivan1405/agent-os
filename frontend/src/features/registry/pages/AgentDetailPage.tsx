import { PencilRuler } from "lucide-react";
import { Link, useParams } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { AgentStatusPill, SourceLabel, VersionText } from "@/components/domain/Agent";
import { CapabilityBoundary } from "@/components/domain/CapabilityBoundary";
import { CostValue } from "@/components/domain/Cost";
import { ProviderIcon } from "@/components/domain/ProviderIcon";
import { Person } from "@/components/ui/Avatar";
import { Chip, SimulatedTag, StatusPill } from "@/components/ui/Badge";
import { ButtonLink } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";
import { KeyValues, Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import {
  CHANNEL_TYPE_LABEL,
  SETUP_LABEL,
  STATE_LABEL,
  STATE_TONE,
  useChannels,
} from "@/features/distribution/api";
import { MODE_LABEL, OUTCOME, useDatasets, useEvalRuns } from "@/features/evaluations/api";
import { groupPricing, primaryCost, tokenSum } from "@/features/finops/api";
import { usePeopleDirectory } from "@/features/identity/api";
import {
  RUN_MODE_LABEL,
  RUN_STATUS_LABEL,
  RUN_STATUS_TONE,
  executionLabel,
  useRuns,
} from "@/features/runtime/api";
import { useDraftForAgent } from "@/features/studio/api";
import { useSession } from "@/lib/auth/session";
import { useCan, useModuleState } from "@/lib/capabilities/CapabilitiesProvider";
import { formatCount, formatDate, formatDuration, formatRelative } from "@/lib/format";
import { providerForRegistry } from "@/lib/providers";
import { VISIBILITY_LABEL, useAgent, useAgentCosts, useAgentVersions, type Agent } from "../api";
import { SimilarAgentsPanel } from "../components/AgentOverlapPanels";
import { AgentMarketplacePanel } from "./AgentMarketplacePanel";

const ORIGIN: Record<Agent["provenance"]["source"], string> = {
  manual: "Registered manually",
  a2a_card: "Imported from an A2A Agent Card",
  studio: "Built in Studio",
};

export function AgentDetailPage() {
  const { agentId = "" } = useParams();
  const agent = useAgent(agentId);
  return (
    <PageFrame title={agent.data?.name ?? "Agent"} crumb={agent.data?.name}>
      <QueryView
        query={agent}
        moduleName="Registry"
        loading={<LoadingState label="Loading agent" rows={8} />}
      >
        {(a) => <AgentDetailView agent={a} />}
      </QueryView>
    </PageFrame>
  );
}

function AgentDetailView({ agent }: { agent: Agent }) {
  const { me } = useSession();
  const canReadMarketplace = useCan("marketplace.listings.read");
  const people = usePeopleDirectory();
  const studioModule = useModuleState("studio") === "available";
  const studioAllowed = useCan("studio.draft.read");
  const studio = studioModule && studioAllowed;
  const draft = useDraftForAgent(agent.id, studio && agent.kind === "native");
  return (
    <>
      <PageHeader
        title={agent.name}
        meta={
          <>
            {agent.kind === "native" ? <ProviderIcon provider="parser" /> : null}
            <AgentStatusPill lifecycle={agent.lifecycle} />
          </>
        }
        description={agent.description}
        actions={
          draft.data ? (
            <ButtonLink
              to={`/studio/${draft.data.id}`}
              variant="primary"
              icon={<PencilRuler aria-hidden="true" />}
            >
              Open in Studio
            </ButtonLink>
          ) : null
        }
      />
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_360px]">
        <div className="flex min-w-0 flex-col gap-4">
          <SimilarAgentsPanel agentId={agent.id} />
          <Versions agentId={agent.id} />
          {agent.kind === "native" ? (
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
          ) : null}
          <Panel aria-labelledby="channels">
            <PanelHeader
              id="channels"
              title="Channels"
              actions={
                <Link to="/channels" className="text-sm text-accent-text hover:underline">
                  All channels
                </Link>
              }
            />
            <CapabilityBoundary moduleId="distribution">
              <AgentChannels agentId={agent.id} />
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
                  label: "Source",
                  value: <SourceLabel kind={agent.kind} protocol={agent.protocol} />,
                },
                {
                  label: "Owner",
                  value: <Person name={people(agent.owner_id)} detail={agent.team} />,
                },
                { label: "Visibility", value: VISIBILITY_LABEL[agent.visibility] },
                { label: "Latest version", value: <VersionText version={agent.latest_version} /> },
                {
                  label: "Runs",
                  value:
                    agent.execution.mode === "hosted" ? "Hosted by Agent OS" : "Outside Agent OS",
                },
                ...(agent.provider
                  ? [
                      {
                        label: "Provider",
                        value: (
                          <span className="inline-flex items-center gap-1.5">
                            <ProviderIcon
                              provider={providerForRegistry(agent.provider)}
                              className="shrink-0"
                              decorative
                            />
                            {agent.provider}
                          </span>
                        ),
                      },
                    ]
                  : []),
                ...(agent.endpoint_url
                  ? [
                      {
                        label: "Endpoint",
                        value: (
                          <span className="flex flex-col gap-1">
                            <span className="code text-xs break-all">{agent.endpoint_url}</span>
                            <StatusPill tone={agent.execution.endpoint_verified ? "ok" : "warn"}>
                              {agent.execution.endpoint_verified ? "Verified" : "Not verified"}
                            </StatusPill>
                          </span>
                        ),
                      },
                    ]
                  : []),
                {
                  label: "Origin",
                  value: `${agent.provenance.external_id ? "Registered from a cloud provider" : ORIGIN[agent.provenance.source]} by ${people(agent.provenance.registered_by)}`,
                },
                { label: "Registered", value: formatDate(agent.created_at) },
                { label: "Updated", value: formatRelative(agent.updated_at) },
              ]}
            />
            {agent.provenance.untrusted_fields.length ? (
              <p className="mt-3 text-xs text-warn-fg">
                {agent.provenance.external_id
                  ? "Unverified cloud metadata: "
                  : "Unverified, from the Agent Card: "}
                {agent.provenance.untrusted_fields.join(", ")}
              </p>
            ) : null}
          </Panel>
          {me?.user.id === agent.owner_id && canReadMarketplace ? (
            <AgentMarketplacePanel key={agent.id} agent={agent} />
          ) : null}
          <CapabilityBoundary moduleId="finops" hideWhenMissing>
            <AgentCost agent={agent} />
          </CapabilityBoundary>
          {agent.capabilities.length || agent.tags.length ? (
            <Panel aria-labelledby="capabilities" className="p-4">
              <h2 id="capabilities" className="mb-3 text-[14px] font-semibold">
                Capabilities and tags
              </h2>
              <div className="flex flex-wrap gap-1.5">
                {agent.capabilities.map((c) => (
                  <Chip key={`c-${c}`}>{c}</Chip>
                ))}
                {agent.tags.map((t) => (
                  <Chip key={`t-${t}`}>#{t}</Chip>
                ))}
              </div>
            </Panel>
          ) : null}
        </div>
      </div>
    </>
  );
}

function Versions({ agentId }: { agentId: string }) {
  const versions = useAgentVersions(agentId);
  const people = usePeopleDirectory();
  return (
    <Panel aria-labelledby="versions">
      <PanelHeader id="versions" title="Versions" subtitle="Published versions are immutable" />
      <QueryView
        query={versions}
        moduleName="Registry"
        compact
        loading={<LoadingState label="Loading versions" rows={3} />}
        isEmpty={(d) => d.items.length === 0}
        empty={<EmptyState title="No published versions yet" compact />}
      >
        {(data) => (
          <Table label="Versions">
            <thead>
              <tr>
                <TH>Version</TH>
                <TH className="hidden md:table-cell">Model</TH>
                <TH>Status</TH>
                <TH>Published</TH>
                <TH className="hidden md:table-cell">By</TH>
              </tr>
            </thead>
            <tbody>
              {data.items.map((v) => (
                <TR key={v.version}>
                  <TD>
                    <span className="code text-xs">v{v.version}</span>
                    <span className="code block max-w-[140px] truncate text-[11px] text-muted">
                      {v.digest}
                    </span>
                  </TD>
                  <TD className="code hidden text-xs md:table-cell">
                    {v.model ? `${v.model.provider}/${v.model.name}` : "—"}
                  </TD>
                  <TD>
                    <StatusPill tone={v.withdrawn_at ? "neutral" : "ok"}>
                      {v.withdrawn_at ? "Withdrawn" : "Published"}
                    </StatusPill>
                  </TD>
                  <TD>{formatDate(v.published_at)}</TD>
                  <TD className="hidden md:table-cell">{people(v.published_by)}</TD>
                </TR>
              ))}
            </tbody>
          </Table>
        )}
      </QueryView>
    </Panel>
  );
}

function AgentCost({ agent }: { agent: Agent }) {
  const { enabled, costs } = useAgentCosts(agent.id);
  const group = costs.get(agent.id);
  const cost = group ? primaryCost(group.costs) : null;
  return (
    <Panel aria-labelledby="cost" className="p-4">
      <h2 id="cost" className="mb-3 text-[14px] font-semibold">
        Usage, last 30 days
      </h2>
      {!enabled ? (
        <p className="text-sm text-muted">Usage isn't available for your role.</p>
      ) : group && cost ? (
        <KeyValues
          items={[
            {
              label: "Tokens",
              value: <span className="num">{formatCount(tokenSum(group.tokens))}</span>,
            },
            {
              label: "Estimated cost",
              value: (
                <span className="inline-flex items-center gap-1.5">
                  <CostValue
                    cost={cost.amount}
                    currency={cost.currency}
                    status={groupPricing(group)}
                  />
                  {groupPricing(group) === "simulated" ? <SimulatedTag /> : null}
                </span>
              ),
            },
          ]}
        />
      ) : (
        <p className="text-sm text-muted">
          {agent.kind === "native"
            ? "No usage recorded yet."
            : "No usage recorded. External agents report usage when their sessions are ingested."}
        </p>
      )}
      <Link
        to={`/usage?agent=${agent.id}`}
        className="mt-3 inline-block text-sm text-accent-text hover:underline"
      >
        Open in Usage & cost
      </Link>
    </Panel>
  );
}

function RecentRuns({ agentId }: { agentId: string }) {
  const runs = useRuns({ agentId }, 5);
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
              <TH className="hidden md:table-cell">Mode</TH>
              <TH>Status</TH>
              <TH align="right">Latency</TH>
              <TH className="hidden md:table-cell">When</TH>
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
                <TD className="hidden md:table-cell">
                  <span className="inline-flex items-center gap-1.5">
                    {RUN_MODE_LABEL[r.mode]}
                    <span className="code text-[11px] text-muted">
                      {executionLabel(r.execution)}
                    </span>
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
                <TD className="hidden md:table-cell">{formatRelative(r.created_at)}</TD>
              </TR>
            ))}
          </tbody>
        </Table>
      )}
    </QueryView>
  );
}

function AgentChannels({ agentId }: { agentId: string }) {
  const channels = useChannels(agentId);
  return (
    <QueryView
      query={channels}
      moduleName="Distribution"
      compact
      loading={<LoadingState label="Loading channels" rows={2} />}
      isEmpty={(d) => d.items.length === 0}
      empty={
        <EmptyState title="Not on any channel" compact>
          Create a channel to publish an approved version.
        </EmptyState>
      }
    >
      {(data) => (
        <ul className="divide-y divide-line-soft">
          {data.items.map((c) => (
            <li key={c.id} className="flex flex-wrap items-center gap-2 px-4 py-2.5 text-sm">
              <Link to={`/channels/${c.id}`} className="min-w-0 flex-1 font-medium hover:underline">
                {c.display_name}
              </Link>
              <span className="text-xs text-fg-2">
                {CHANNEL_TYPE_LABEL[c.type]} · <span className="code">v{c.agent_version}</span> ·{" "}
                {SETUP_LABEL[c.setup_status]}
              </span>
              <StatusPill tone={STATE_TONE[c.state]}>{STATE_LABEL[c.state]}</StatusPill>
            </li>
          ))}
        </ul>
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
