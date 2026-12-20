import { Link, useParams } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { CostValue } from "@/components/domain/Cost";
import { ProviderIcon } from "@/components/domain/ProviderIcon";
import { Chip } from "@/components/ui/Badge";
import { PageHeader } from "@/components/ui/PageHeader";
import { KeyValues, Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { groupPricing, primaryCost, sinceWindow, useCostGroups } from "@/features/finops/api";
import { useAgentNames } from "@/features/registry/api";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatCount, formatDateTime } from "@/lib/format";
import { providerForTool } from "@/lib/providers";
import { SOURCE_KIND_LABEL, tokenTotal, useIngestedSession, type IngestedSession } from "../api";

const TOKEN_ROWS = [
  ["input_uncached", "Input (uncached)"],
  ["cache_read", "Cache read"],
  ["cache_write", "Cache write"],
  ["output", "Output"],
  ["reasoning", "Reasoning"],
] as const;

const MAPPING_LABEL: Record<IngestedSession["mapping"], string> = {
  project: "Mapped through its project",
  source: "Mapped through its source",
  unmapped: "Unmapped",
};

export function SessionDetailPage() {
  const { sessionId = "" } = useParams();
  const session = useIngestedSession(sessionId);
  const title = session.data?.project_label ?? "Session";
  return (
    <PageFrame title={title} crumb={session.data ? title : undefined}>
      <QueryView
        query={session}
        moduleName="Ingestion"
        loading={<LoadingState label="Loading session" rows={6} />}
      >
        {(s) => <SessionView session={s} />}
      </QueryView>
    </PageFrame>
  );
}

function SessionView({ session: s }: { session: IngestedSession }) {
  const names = useAgentNames(useCan("registry.agents.read"));
  const costs = useCostGroups("session", sinceWindow(s.started_at), s.kind);
  const total = tokenTotal(s.tokens);
  const label = SOURCE_KIND_LABEL[s.kind];
  return (
    <>
      <PageHeader
        title={s.project_label ?? "Unnamed project"}
        description={`${label} session · metadata, token usage and estimated cost only`}
        meta={<span className="code text-xs">{s.session_id}</span>}
      />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
        <Panel aria-labelledby="session-summary">
          <PanelHeader id="session-summary" title="Session" />
          <KeyValues
            className="p-4"
            items={[
              {
                label: "Platform",
                value: (
                  <span className="inline-flex items-center gap-1.5">
                    <ProviderIcon provider={providerForTool(s.kind)} decorative />
                    {label}
                  </span>
                ),
              },
              {
                label: "Project",
                value: s.project_key ? (
                  <Link
                    to={`/ingestion/projects/${encodeURIComponent(s.project_key)}`}
                    className="code hover:underline"
                  >
                    {s.project_label ?? s.project_key}
                  </Link>
                ) : (
                  <span className="code">{s.project_label ?? "—"}</span>
                ),
              },
              {
                label: "Agent",
                value: s.agent_id ? (
                  <Link to={`/registry/${s.agent_id}`} className="hover:underline">
                    {names.data?.get(s.agent_id) ?? "Agent"}
                  </Link>
                ) : (
                  <span className="text-muted">Unmapped</span>
                ),
              },
              { label: "Mapping", value: MAPPING_LABEL[s.mapping] },
              {
                label: "Started (UTC)",
                value: s.started_at ? formatDateTime(s.started_at) : "—",
              },
              { label: "Ended (UTC)", value: s.ended_at ? formatDateTime(s.ended_at) : "—" },
              { label: "Messages", value: formatCount(s.message_count) },
              { label: "Tool calls", value: formatCount(s.tool_call_count) },
              {
                label: "Models",
                value: s.models.length ? (
                  <span className="flex flex-wrap gap-1">
                    {s.models.map((m) => (
                      <Chip key={m}>{m}</Chip>
                    ))}
                  </span>
                ) : (
                  "—"
                ),
              },
              {
                label: "Tools used",
                value: s.tool_names.length ? (
                  <span className="flex flex-wrap gap-1">
                    {s.tool_names.map((t) => (
                      <Chip key={t}>{t}</Chip>
                    ))}
                  </span>
                ) : (
                  "—"
                ),
              },
            ]}
          />
        </Panel>
        <Panel aria-labelledby="session-usage">
          <PanelHeader
            id="session-usage"
            title="Tokens and cost"
            subtitle={`${formatCount(s.usage_record_count)} usage records`}
          />
          <Table label="Token breakdown">
            <thead>
              <tr>
                <TH>Category</TH>
                <TH align="right">Tokens</TH>
              </tr>
            </thead>
            <tbody>
              {TOKEN_ROWS.map(([key, name]) => (
                <TR key={key}>
                  <TD>{name}</TD>
                  <TD align="right" className="num">
                    {s.tokens[key] === null ? (
                      <span className="text-muted">Not reported</span>
                    ) : (
                      formatCount(s.tokens[key])
                    )}
                  </TD>
                </TR>
              ))}
              <TR>
                <TD className="font-medium">Total</TD>
                <TD align="right" className="num font-medium">
                  {total === null ? "—" : formatCount(total)}
                </TD>
              </TR>
              <TR>
                <TD className="font-medium">Estimated cost</TD>
                <TD align="right">
                  <SessionCost session={s} costs={costs} />
                </TD>
              </TR>
            </tbody>
          </Table>
        </Panel>
      </div>
    </>
  );
}

function SessionCost({
  session,
  costs,
}: {
  session: IngestedSession;
  costs: ReturnType<typeof useCostGroups>;
}) {
  if (session.usage_record_count === 0) return <span className="text-muted">—</span>;
  if (!costs.enabled) return <span className="text-muted">Unavailable</span>;
  const group = costs.groups.get(session.session_id);
  if (!group) return <span className="text-muted">—</span>;
  const cost = primaryCost(group.costs);
  return (
    <CostValue
      cost={cost.amount}
      currency={cost.currency}
      status={groupPricing(group)}
      unmeteredLabel="Unpriced"
    />
  );
}
