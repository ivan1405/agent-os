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
  isRemoteKind,
  isUnregistered,
  tokenTotal,
  useRegisterTool,
  useTools,
  type DiscoveredTool,
} from "@/features/ingestion/api";
import { errorMessage } from "@/lib/api/errors";
import { useCan, useModuleState } from "@/lib/capabilities/CapabilitiesProvider";
import { formatCount, formatRelative } from "@/lib/format";
import { providerForSource } from "@/lib/providers";

/** Coding agents seen in imported sessions that nobody registered yet, like agentsview lists them. */
export function DiscoveredTools() {
  const available = useModuleState("ingestion") === "available";
  const canRead = useCan("ingestion.sessions.read");
  const canRegister = useCan("registry.agents.register");
  const canMap = useCan("ingestion.mappings.manage");
  const tools = useTools(available && canRead);
  const discovered = (tools.data?.items ?? []).filter(isUnregistered);
  const first = discovered
    .map((t) => t.first_active_at)
    .filter((at): at is string => at !== null)
    .sort()[0];
  const costs = useCostGroups("source", sinceWindow(first));
  if (discovered.length === 0) return null;
  return (
    <Panel aria-labelledby="discovered-agents">
      <PanelHeader
        id="discovered-agents"
        title="Discovered agents"
        subtitle="Coding agents found in imported sessions or connected accounts. Register one to own it."
      />
      <Table label="Discovered coding agents">
        <thead>
          <tr>
            <TH>Agent</TH>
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
  const remote = isRemoteKind(tool.kind);
  const name = tool.connection_name ?? label;
  const tokens = tokenTotal(tool.tokens);
  const group = remote ? undefined : costs.groups.get(tool.kind);
  const cost = group ? primaryCost(group.costs) : null;
  const sample = tool.sources.length > 0 && tool.sources.every((s) => s.simulated);
  return (
    <TR>
      <TD>
        <span className="flex items-center gap-2">
          <ProviderIcon provider={providerForSource(tool.kind)} className="shrink-0" />
          <span className="font-semibold text-fg">{name}</span>
          {sample ? <SimulatedTag>Sample data</SimulatedTag> : null}
        </span>
        <p className="text-[12.5px] text-muted">
          {remote ? `${label} · Remote connection` : null}
          {remote && tool.models.length ? " · " : null}
          {tool.models.length ? tool.models.join(", ") : remote ? null : "No model reported"}
        </p>
      </TD>
      <TD align="right" className="num">
        {remote ? "—" : formatCount(tool.session_count)}
      </TD>
      <TD className="hidden whitespace-nowrap md:table-cell">
        {tool.last_active_at ? formatRelative(tool.last_active_at) : "—"}
      </TD>
      <TD align="right" className="num hidden sm:table-cell">
        {tokens === null ? <span className="text-muted">Not reported</span> : formatCount(tokens)}
      </TD>
      <TD align="right">
        {remote ? (
          <Link to="/ingestion" className="text-muted hover:underline">
            Account reports
          </Link>
        ) : !costs.enabled ? (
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
              Open agent
            </Link>
          ) : (
            <Button
              size="sm"
              variant="primary"
              loading={register.isPending}
              aria-label={`Register ${name}`}
              onClick={() =>
                register.mutate(tool, {
                  onSuccess: () =>
                    toast.success(
                      remote
                        ? `${name} registered with you as owner.`
                        : `${label} registered with you as owner. Its sessions and cost are attributed to it.`,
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
