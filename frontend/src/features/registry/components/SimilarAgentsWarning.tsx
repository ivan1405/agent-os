import { GitCompareArrows } from "lucide-react";
import { Link } from "react-router";
import { InlineNotice } from "@/components/ui/States";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { useCheckSimilarAgents, type SimilarAgentsQuery } from "../api";
import { MatchPercent } from "./AgentOverlapPanels";

export function SimilarAgentsWarning({ input }: { input: Partial<SimilarAgentsQuery> }) {
  const canRead = useCan("registry.agents.read");
  const query = useCheckSimilarAgents(input, canRead);
  if (query.isError || !query.data?.items.length) return null;
  return (
    <InlineNotice tone="warn">
      <div className="flex items-start gap-2.5">
        <GitCompareArrows aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
        <div className="min-w-0">
          <p className="font-semibold">Check before you build</p>
          <p>
            Similar agents already exist. Review them for reuse, or continue if you need a new one.
          </p>
          <ul className="mt-2 space-y-1" aria-label="Possible matches">
            {query.data.items.map(({ agent, score }) => (
              <li key={agent.id} className="flex flex-wrap items-center gap-x-2 gap-y-1">
                <Link
                  to={`/registry/${agent.id}`}
                  className="font-semibold underline underline-offset-2"
                >
                  {agent.name}
                </Link>
                {agent.team ? <span className="text-xs">{agent.team}</span> : null}
                <MatchPercent score={score} />
              </li>
            ))}
          </ul>
        </div>
      </div>
    </InlineNotice>
  );
}
