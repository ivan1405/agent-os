import { GitCompareArrows } from "lucide-react";
import { Link } from "react-router";
import { AgentStatusPill, SourceLabel } from "@/components/domain/Agent";
import { Chip, StatusPill } from "@/components/ui/Badge";
import { Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { LoadingState } from "@/components/ui/States";
import { usePeopleDirectory } from "@/features/identity/api";
import { useSimilarAgents, type Agent, type useDuplicateClusters } from "../api";

const match = new Intl.NumberFormat(undefined, { style: "percent", maximumFractionDigits: 0 });

export function MatchPercent({ score }: { score: number }) {
  return <StatusPill tone="warn">{match.format(score)} match</StatusPill>;
}

function Reasons({ items }: { items: string[] }) {
  return items.length ? (
    <ul aria-label="Match reasons" className="flex flex-wrap gap-1.5">
      {items.map((reason) => (
        <li key={reason}>
          <Chip className="whitespace-normal">{reason}</Chip>
        </li>
      ))}
    </ul>
  ) : null;
}

function AgentSummary({
  agent,
  owner,
  score,
  capabilities,
}: {
  agent: Agent;
  owner: string;
  score?: number;
  capabilities?: boolean;
}) {
  return (
    <div className="flex min-w-0 flex-col gap-1.5">
      <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
        <Link
          to={`/registry/${agent.id}`}
          className="text-sm font-semibold text-fg hover:text-accent-text hover:underline"
        >
          {agent.name}
        </Link>
        {score !== undefined ? <MatchPercent score={score} /> : null}
        <AgentStatusPill lifecycle={agent.lifecycle} />
      </div>
      <div className="flex flex-wrap items-center gap-x-2 gap-y-1 text-xs text-fg-2">
        <span>
          {agent.team ?? "No team"} · {owner}
        </span>
        <SourceLabel kind={agent.kind} protocol={agent.protocol} />
      </div>
      {capabilities ? (
        <p className="text-xs text-muted [overflow-wrap:anywhere]">
          Capabilities: {agent.capabilities.length ? agent.capabilities.join(", ") : "None listed"}
        </p>
      ) : null}
    </div>
  );
}

export function PossibleDuplicates({ query }: { query: ReturnType<typeof useDuplicateClusters> }) {
  const people = usePeopleDirectory();
  return (
    <Panel aria-labelledby="possible-duplicates">
      <PanelHeader
        id="possible-duplicates"
        title={
          <span className="flex items-center gap-2">
            <GitCompareArrows aria-hidden="true" className="size-4 text-warn-fg" />
            Possible duplicates
          </span>
        }
        subtitle="Compare agents that may do the same work before building another."
      />
      <QueryView
        query={query}
        moduleName="Registry"
        compact
        isEmpty={(data) => !data.items.length}
        empty={<p className="px-4 py-3 text-sm text-muted">No possible duplicates found.</p>}
        loading={
          <div className="p-4">
            <LoadingState label="Checking for duplicates" rows={1} />
          </div>
        }
      >
        {(data) => (
          <ul className="divide-y divide-line-soft">
            {data.items.map((cluster) => (
              <li key={cluster.id} className="space-y-2.5 px-4 py-3">
                <div className="flex flex-wrap items-center gap-x-3 gap-y-2">
                  <MatchPercent score={cluster.score} />
                  <Reasons items={cluster.reasons} />
                </div>
                <ul
                  aria-label="Agents in cluster"
                  className="grid gap-2 sm:grid-cols-2 xl:grid-cols-3"
                >
                  {cluster.agents.map((agent) => (
                    <li
                      key={agent.id}
                      className="rounded-md border border-line-soft bg-surface-2 px-3 py-2"
                    >
                      <AgentSummary agent={agent} owner={people(agent.owner_id)} capabilities />
                    </li>
                  ))}
                </ul>
              </li>
            ))}
          </ul>
        )}
      </QueryView>
    </Panel>
  );
}

export function SimilarAgentsPanel({ agentId }: { agentId: string }) {
  const query = useSimilarAgents(agentId);
  const people = usePeopleDirectory();
  return (
    <Panel aria-labelledby="similar-agents">
      <PanelHeader
        id="similar-agents"
        title={
          <span className="flex items-center gap-2">
            <GitCompareArrows aria-hidden="true" className="size-4 text-accent-text" />
            Similar agents
          </span>
        }
        subtitle="Agents you can view that may do related work."
      />
      <QueryView
        query={query}
        moduleName="Registry"
        compact
        isEmpty={(data) => !data.items.length}
        empty={<p className="px-4 py-3 text-sm text-muted">No similar agents found.</p>}
        loading={
          <div className="p-4">
            <LoadingState label="Finding similar agents" rows={1} />
          </div>
        }
      >
        {(data) => (
          <ul className="divide-y divide-line-soft">
            {data.items.map(({ agent, score, reasons }) => (
              <li key={agent.id} className="space-y-2 px-4 py-3">
                <AgentSummary agent={agent} owner={people(agent.owner_id)} score={score} />
                <Reasons items={reasons} />
              </li>
            ))}
          </ul>
        )}
      </QueryView>
    </Panel>
  );
}
