import { Link } from "react-router";
import { CostValue } from "@/components/domain/Cost";
import { ProviderIcon } from "@/components/domain/ProviderIcon";
import { SimulatedTag } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Panel, PanelHeader } from "@/components/ui/Panel";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";
import { groupPricing, primaryCost, sinceWindow, useCostGroups } from "@/features/finops/api";
import {
  SOURCE_KIND_LABEL,
  isUnregistered,
  tokenTotal,
  useRegisterTool,
  useTools,
  type DiscoveredTool,
} from "@/features/ingestion/api";
import { errorMessage } from "@/lib/api/errors";
import { useCan, useModuleState } from "@/lib/capabilities/CapabilitiesProvider";
import { formatCount, formatRelative } from "@/lib/format";
import { providerForAgent, providerForSource } from "@/lib/providers";
import { ALL_AGENTS, useOrgAgents } from "../api";

export function DiscoveredTools() {
  const available = useModuleState("ingestion") === "available";
  const canRead = useCan("ingestion.sessions.read");
  const canRegister = useCan("registry.agents.register");
  const canMap = useCan("ingestion.mappings.manage");
  const tools = useTools(available && canRead);
  const assistants = useOrgAgents({ ...ALL_AGENTS, kind: "assistant" });
  const discovered = (tools.data?.items ?? []).filter(isUnregistered);
  const first = discovered
    .map((t) => t.first_active_at)
    .filter((at): at is string => at !== null)
    .sort()[0];
  const costs = useCostGroups("source", sinceWindow(first));
  const registered = assistants.data?.items ?? [];
  if (discovered.length === 0 && registered.length === 0) return null;
  return (
    <Panel aria-labelledby="ai-assistants">
      <PanelHeader
        id="ai-assistants"
        title="AI assistants"
        subtitle="Coding tools are tracked for usage and spend, separately from your agents."
        actions={
          <Link
            className="text-sm text-accent hover:underline"
            to="/usage?assistants=1&group=source"
          >
            View usage
          </Link>
        }
      />
      {registered.length ? (
        <ul aria-label="Registered AI assistants" className="flex flex-wrap gap-2 px-4 py-3">
          {registered.map((assistant) => (
            <li key={assistant.id}>
              <Link
                className="inline-flex items-center gap-2 rounded-md border border-line px-3 py-2 text-sm hover:bg-surface-2"
                to={`/registry/${assistant.id}`}
              >
                <ProviderIcon
                  provider={providerForAgent(assistant.kind, assistant.provider) ?? "generic"}
                />
                {assistant.name}
              </Link>
            </li>
          ))}
        </ul>
      ) : null}
      {discovered.length ? (
        <Table label="Discovered coding tools">
          <thead>
            <tr>
              <TH>Tool</TH>
              <TH align="right">Sessions</TH>
              <TH className="hidden md:table-cell">Last used</TH>
              <TH align="right" className="hidden sm:table-cell">
                Tokens
              </TH>
              <TH align="right">Cost</TH>
              {canRegister && canMap ? (
                <TH>
                  <span className="sr-only">Action</span>
                </TH>
              ) : null}
            </tr>
          </thead>
          <tbody>
            {discovered.map((tool) => (
              <DiscoveredRow
                key={tool.sources[0]?.id ?? tool.kind}
                tool={tool}
                costs={costs}
                canRegister={canRegister && canMap}
              />
            ))}
          </tbody>
        </Table>
      ) : null}
    </Panel>
  );
}

function DiscoveredRow({
  tool,
  costs,
  canRegister,
}: {
  tool: DiscoveredTool;
  costs: ReturnType<typeof useCostGroups>;
  canRegister: boolean;
}) {
  const register = useRegisterTool();
  const toast = useToast();
  const label = SOURCE_KIND_LABEL[tool.kind];
  const tokens = tokenTotal(tool.tokens);
  const group = costs.groups.get(tool.kind);
  const cost = group ? primaryCost(group.costs) : null;
  const sample = tool.sources.length > 0 && tool.sources.every((s) => s.simulated);
  return (
    <TR>
      <TD>
        <span className="flex items-center gap-2">
          <ProviderIcon provider={providerForSource(tool.kind)} className="shrink-0" />
          <span className="font-semibold text-fg">{label}</span>
          {sample ? <SimulatedTag>Sample data</SimulatedTag> : null}
        </span>
        <p className="text-[12.5px] text-muted">
          {tool.models.length ? tool.models.join(", ") : "No model reported"}
        </p>
      </TD>
      <TD align="right" className="num">
        {formatCount(tool.session_count)}
      </TD>
      <TD className="hidden whitespace-nowrap md:table-cell">
        {tool.last_active_at ? formatRelative(tool.last_active_at) : "—"}
      </TD>
      <TD align="right" className="num hidden sm:table-cell">
        {tokens === null ? <span className="text-muted">Not reported</span> : formatCount(tokens)}
      </TD>
      <TD align="right">
        {!costs.enabled ? (
          <span className="text-muted">Unavailable</span>
        ) : group && cost ? (
          <CostValue
            cost={cost.amount}
            currency={cost.currency}
            status={groupPricing(group)}
            unmeteredLabel="Unpriced"
          />
        ) : (
          <span className="text-muted">—</span>
        )}
      </TD>
      {canRegister ? (
        <TD align="right">
          {register.data ? (
            <Link to={`/registry/${register.data.id}`} className="hover:underline">
              Open assistant
            </Link>
          ) : (
            <Button
              size="sm"
              variant="primary"
              loading={register.isPending}
              aria-label={`Register ${label}`}
              onClick={() =>
                register.mutate(tool, {
                  onSuccess: () =>
                    toast.success(
                      `${label} registered with you as owner. Its sessions and cost are attributed to it.`,
                    ),
                  onError: (e) => toast.error(errorMessage(e)),
                })
              }
            >
              Register
            </Button>
          )}
        </TD>
      ) : null}
    </TR>
  );
}
