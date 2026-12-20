import {
  Boxes,
  CircleCheck,
  FileJson,
  GitCompareArrows,
  LayoutGrid,
  List,
  Plus,
  UsersRound,
} from "lucide-react";
import { useCallback } from "react";
import { Link } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { AgentStatusPill, SourceLabel, VersionText } from "@/components/domain/Agent";
import { CostValue } from "@/components/domain/Cost";
import { ProviderIcon } from "@/components/domain/ProviderIcon";
import { Person } from "@/components/ui/Avatar";
import { Chip } from "@/components/ui/Badge";
import { Button, ButtonLink } from "@/components/ui/Button";
import { cn } from "@/components/ui/cn";
import { FilterSelect, SearchInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { Tabs } from "@/components/ui/Tabs";
import { groupPricing, primaryCost, tokenSum, type CostGroup } from "@/features/finops/api";
import { usePeopleDirectory } from "@/features/identity/api";
import { useSession } from "@/lib/auth/session";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatCompact, formatCount } from "@/lib/format";
import { useCursor, useSearchState } from "@/lib/hooks/useSearchState";
import { useSearchText } from "@/lib/hooks/useSearchText";
import { providerForAgent } from "@/lib/providers";
import {
  ALL_AGENTS,
  KIND_LABEL,
  LIFECYCLE_LABEL,
  VISIBILITY_LABEL,
  useAgentCosts,
  useAgents,
  useDuplicateClusters,
  useOrgAgents,
  type Agent,
  type AgentLifecycle,
  type Visibility,
} from "../api";
import { PossibleDuplicates } from "../components/AgentOverlapPanels";
import { DiscoveredTools } from "./DiscoveredTools";
import { CloudAgents } from "./CloudAgents";
import { AgentShareAction } from "./AgentMarketplacePanel";

const DEFAULTS = {
  q: "",
  tab: "all",
  team: "",
  owner: "",
  lifecycle: "",
  visibility: "",
  view: "",
  group: "",
};

const KINDS = ["native", "external", "partner"];
const GROUPS = [
  { value: "team", label: "Team" },
  { value: "owner", label: "Owner" },
  { value: "kind", label: "Kind" },
  { value: "lifecycle", label: "Lifecycle" },
] as const;
type GroupKey = (typeof GROUPS)[number]["value"];

type Costs = { enabled: boolean; costs: Map<string, CostGroup> };

function groupAgents(agents: Agent[], group: GroupKey, people: (id: string) => string) {
  const groups = new Map<string, { key: string; label: string; agents: Agent[] }>();
  for (const agent of agents) {
    const [key, label] =
      group === "team"
        ? [agent.team ?? "", agent.team ?? "No team"]
        : group === "owner"
          ? [agent.owner_id, people(agent.owner_id)]
          : group === "kind"
            ? [agent.kind, KIND_LABEL[agent.kind]]
            : [agent.lifecycle, LIFECYCLE_LABEL[agent.lifecycle]];
    const existing = groups.get(key);
    if (existing) existing.agents.push(agent);
    else groups.set(key, { key, label, agents: [agent] });
  }
  return [...groups.values()].sort((a, b) => a.label.localeCompare(b.label));
}

export function RegistryPage() {
  const [s, set] = useSearchState(DEFAULTS);
  const { cursor, hasPrevious, next, previous } = useCursor();
  const { me, role } = useSession();
  const view = s.view === "table" ? "table" : "cards";
  const canWrite = useCan("registry.agents.register");
  const canImport = useCan("registry.imports.manage");
  const canReadMarketplace = useCan("marketplace.listings.read");
  const showShare = canReadMarketplace;
  const commitQuery = useCallback((q: string) => set({ q }), [set]);
  const [text, setText] = useSearchText(s.q, commitQuery);
  const organization = useOrgAgents(ALL_AGENTS);
  const visible = organization.data?.items;
  const teams = [...new Set(visible?.flatMap((agent) => (agent.team ? [agent.team] : [])))].sort();
  const people = usePeopleDirectory();
  const owners = [...new Set(visible?.map((agent) => agent.owner_id))]
    .map((value) => ({ value, label: people(value) }))
    .sort((a, b) => a.label.localeCompare(b.label));
  const admin = role === "admin";
  const duplicates = useDuplicateClusters(admin);
  const costs = useAgentCosts();
  const group = GROUPS.find(({ value }) => value === s.group)?.value;
  const filters = {
    q: s.q,
    kind: KINDS.includes(s.tab) ? s.tab : "",
    owner_id: s.tab === "mine" ? (me?.user.id ?? "") : s.owner,
    team: s.team,
    lifecycle: s.lifecycle,
    visibility: s.visibility,
  };
  const filtered = Object.values(filters).some(Boolean);
  const pagedAgents = useAgents({ ...filters, cursor }, 25, !group);
  const groupedAgents = useOrgAgents(filters, !!group && filtered);
  const agents = !group ? pagedAgents : filtered ? groupedAgents : organization;
  const summary = [
    { label: "Total visible agents", value: visible?.length, icon: Boxes },
    {
      label: "Active",
      value: visible?.filter((agent) => agent.lifecycle === "active").length,
      icon: CircleCheck,
    },
    { label: "Teams", value: visible ? teams.length : undefined, icon: UsersRound },
    ...(admin
      ? [
          {
            label: "Possible duplicates",
            value: duplicates.data?.total_agents_in_clusters,
            icon: GitCompareArrows,
          },
        ]
      : []),
  ];

  return (
    <PageFrame title="Registry">
      <PageHeader
        eyebrow="Agent catalog"
        title="Registry"
        description="Discover the agents you can access across your organization. Find who owns them and what you can reuse."
        actions={
          <>
            {canImport ? (
              <ButtonLink to="/registry/import" icon={<FileJson aria-hidden="true" />}>
                Import Agent Card
              </ButtonLink>
            ) : null}
            {canWrite ? (
              <ButtonLink to="/registry/new" variant="primary" icon={<Plus aria-hidden="true" />}>
                Register agent
              </ButtonLink>
            ) : null}
          </>
        }
      />
      <Panel aria-label="Catalog summary">
        <dl
          className={cn(
            "grid grid-cols-2 gap-3 p-3 sm:gap-4 sm:px-4",
            admin ? "sm:grid-cols-4" : "sm:grid-cols-3",
          )}
        >
          {summary.map(({ label, value, icon: Icon }) => (
            <div key={label} className="flex min-w-0 items-center gap-2 sm:gap-3">
              <span
                className={cn(
                  "grid size-8 shrink-0 place-items-center rounded-md bg-accent-soft text-accent-text",
                  label === "Possible duplicates" && "bg-warn-bg text-warn-fg",
                )}
              >
                <Icon aria-hidden="true" className="size-4" />
              </span>
              <div className="min-w-0">
                <dt className="text-xs leading-tight text-muted">{label}</dt>
                <dd className="text-lg leading-tight font-semibold tabular-nums">
                  {value === undefined ? "—" : formatCount(value)}
                </dd>
              </div>
            </div>
          ))}
        </dl>
      </Panel>
      <Tabs
        label="Agent source"
        value={s.tab}
        onValueChange={(tab) => set({ tab })}
        items={[
          { value: "all", label: "All" },
          { value: "native", label: "Native" },
          { value: "external", label: "External" },
          { value: "partner", label: "Partner" },
          { value: "mine", label: "My agents" },
        ]}
      />
      <div role="search" aria-label="Filter agents" className="flex flex-wrap items-center gap-2">
        <SearchInput
          label="Filter agents"
          placeholder="Filter by name or capability"
          value={text}
          onChange={(e) => setText(e.target.value)}
          className="w-full sm:w-80"
        />
        {s.tab !== "mine" ? (
          <FilterSelect
            label="Owner"
            value={s.owner}
            onChange={(owner) => set({ owner })}
            options={owners}
          />
        ) : null}
        <FilterSelect
          label="Team"
          value={s.team}
          onChange={(team) => set({ team })}
          options={teams.map((t) => ({ value: t, label: t }))}
        />
        <FilterSelect
          label="Lifecycle"
          value={s.lifecycle}
          onChange={(lifecycle) => set({ lifecycle })}
          options={(Object.keys(LIFECYCLE_LABEL) as AgentLifecycle[]).map((v) => ({
            value: v,
            label: LIFECYCLE_LABEL[v],
          }))}
        />
        <FilterSelect
          label="Visibility"
          value={s.visibility}
          onChange={(visibility) => set({ visibility })}
          options={(Object.keys(VISIBILITY_LABEL) as Visibility[]).map((v) => ({
            value: v,
            label: VISIBILITY_LABEL[v],
          }))}
        />
        <FilterSelect
          label="Group by"
          value={group ?? ""}
          onChange={(value) => set({ group: value })}
          options={[...GROUPS]}
          allLabel="None"
        />
        <div className="ml-auto">
          <Segmented
            label="View"
            value={view}
            onChange={(v) => set({ view: v }, { keepCursor: true })}
            items={[
              { value: "cards", label: "Cards", icon: <LayoutGrid aria-hidden="true" /> },
              { value: "table", label: "List", icon: <List aria-hidden="true" /> },
            ]}
          />
        </div>
      </div>
      <QueryView
        query={agents}
        moduleName="Registry"
        isEmpty={(d) => d.items.length === 0}
        loading={
          <Panel>
            <LoadingState label="Loading agents" rows={8} />
          </Panel>
        }
        empty={
          <Panel>
            {filtered ? (
              <EmptyState
                title="No agents match these filters"
                action={
                  <Button
                    onClick={() =>
                      set({ q: "", tab: "all", owner: "", team: "", lifecycle: "", visibility: "" })
                    }
                  >
                    Clear filters
                  </Button>
                }
              >
                Try a different search or remove a filter.
              </EmptyState>
            ) : (
              <EmptyState
                title="No agents registered yet"
                action={
                  canWrite ? (
                    <ButtonLink to="/registry/new" variant="primary">
                      Register agent
                    </ButtonLink>
                  ) : null
                }
              >
                Build one in Studio, register an agent that runs elsewhere, or register a coding
                agent discovered in your imported sessions.
              </EmptyState>
            )}
          </Panel>
        }
      >
        {(data) => {
          if (group) {
            return (
              <div className="flex flex-col gap-3" aria-busy={agents.isFetching || undefined}>
                {groupAgents(data.items, group, people).map(
                  ({ key, label, agents: items }, index) => {
                    const heading = `agent-group-${index}`;
                    const count = `${formatCount(items.length)} ${items.length === 1 ? "agent" : "agents"}`;
                    return (
                      <Panel key={key} aria-labelledby={heading}>
                        <PanelHeader id={heading} title={label} actions={<Chip>{count}</Chip>} />
                        {view === "table" ? (
                          <AgentTable agents={items} costs={costs} showShare={showShare} />
                        ) : (
                          <div className="p-3">
                            <AgentCards agents={items} costs={costs} showShare={showShare} />
                          </div>
                        )}
                      </Panel>
                    );
                  },
                )}
              </div>
            );
          }
          const footer = (
            <Pagination
              summary={
                <>
                  {`${data.items.length} ${data.items.length === 1 ? "agent" : "agents"} on this page`}
                  {costs.enabled ? " · tokens and estimated cost over the last 30 days" : ""}
                </>
              }
              hasPrevious={hasPrevious}
              nextCursor={data.next_cursor}
              onPrevious={previous}
              onNext={next}
            />
          );
          return view === "table" ? (
            <Panel aria-busy={agents.isFetching || undefined}>
              <AgentTable agents={data.items} costs={costs} showShare={showShare} />
              {footer}
            </Panel>
          ) : (
            <div className="flex flex-col gap-3" aria-busy={agents.isFetching || undefined}>
              <AgentCards agents={data.items} costs={costs} showShare={showShare} />
              <Panel>{footer}</Panel>
            </div>
          );
        }}
      </QueryView>
      {admin ? <PossibleDuplicates query={duplicates} /> : null}
      {s.tab === "all" || s.tab === "mine" ? <DiscoveredTools /> : null}
      {s.tab === "mine" ? <CloudAgents /> : null}
    </PageFrame>
  );
}

function Tokens({ costs, id, compact = false }: { costs: Costs; id: string; compact?: boolean }) {
  const group = costs.costs.get(id);
  if (!costs.enabled || !group) return <span className="text-muted">—</span>;
  return (
    <span className="num">{(compact ? formatCompact : formatCount)(tokenSum(group.tokens))}</span>
  );
}

function Cost({ costs, id }: { costs: Costs; id: string }) {
  if (!costs.enabled) return <span className="text-muted">Unavailable</span>;
  const group = costs.costs.get(id);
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

function AgentTable({
  agents,
  costs,
  showShare,
}: {
  agents: Agent[];
  costs: Costs;
  showShare: boolean;
}) {
  const people = usePeopleDirectory();
  return (
    <Table label="Agents">
      <thead>
        <tr>
          <TH>Agent</TH>
          <TH className="hidden lg:table-cell">Source</TH>
          <TH className="hidden md:table-cell">Owner</TH>
          <TH>Lifecycle</TH>
          <TH className="hidden xl:table-cell">Version</TH>
          <TH className="hidden xl:table-cell">Visibility</TH>
          {showShare ? <TH>Marketplace</TH> : null}
          <TH align="right" className="hidden sm:table-cell">
            Tokens 30d
          </TH>
          <TH align="right">Cost 30d</TH>
        </tr>
      </thead>
      <tbody>
        {agents.map((a) => (
          <TR key={a.id}>
            <TD className="max-w-[260px]">
              <div className="flex items-center gap-1.5">
                <AgentProviderIcon agent={a} />
                <Link to={`/registry/${a.id}`} className="font-semibold text-fg hover:underline">
                  {a.name}
                </Link>
              </div>
              <p className="truncate text-[12.5px] text-muted">{a.description}</p>
            </TD>
            <TD className="hidden lg:table-cell">
              <SourceLabel kind={a.kind} protocol={a.protocol} />
            </TD>
            <TD className="hidden md:table-cell">
              <Person name={people(a.owner_id)} detail={a.team} />
            </TD>
            <TD>
              <AgentStatusPill lifecycle={a.lifecycle} />
            </TD>
            <TD className="hidden xl:table-cell">
              <VersionText version={a.latest_version} />
            </TD>
            <TD className="hidden xl:table-cell text-fg-2">{VISIBILITY_LABEL[a.visibility]}</TD>
            {showShare ? (
              <TD>
                <AgentShareAction agent={a} />
              </TD>
            ) : null}
            <TD align="right" className="hidden sm:table-cell">
              <Tokens costs={costs} id={a.id} />
            </TD>
            <TD align="right">
              <Cost costs={costs} id={a.id} />
            </TD>
          </TR>
        ))}
      </tbody>
    </Table>
  );
}

function AgentCards({
  agents,
  costs,
  showShare,
}: {
  agents: Agent[];
  costs: Costs;
  showShare: boolean;
}) {
  const people = usePeopleDirectory();
  return (
    <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" aria-label="Agents">
      {agents.map((a) => (
        <li
          key={a.id}
          className="flex min-w-0 flex-col gap-4 rounded-xl border border-line bg-surface p-4 shadow-card transition-colors hover:border-accent/40"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="grid size-10 shrink-0 place-items-center rounded-lg border border-line bg-surface-2">
              {providerForAgent(a.kind, a.provider) ? (
                <AgentProviderIcon agent={a} className="size-6" />
              ) : (
                <Boxes aria-hidden="true" className="size-5 text-accent-text" />
              )}
            </span>
            <AgentStatusPill lifecycle={a.lifecycle} />
          </div>
          <div className="space-y-1">
            <h3 className="text-base leading-tight font-semibold">
              <Link
                to={`/registry/${a.id}`}
                className="text-fg hover:text-accent-text hover:underline"
              >
                {a.name}
              </Link>
            </h3>
            <p className="line-clamp-2 text-[13px] text-fg-2">{a.description}</p>
          </div>
          <div className="flex flex-wrap items-center justify-between gap-2 text-[12.5px]">
            <Person name={people(a.owner_id)} detail={a.team ?? "No team"} />
            <SourceLabel kind={a.kind} protocol={a.protocol} />
          </div>
          <dl className="mt-auto grid grid-cols-[auto_1fr_1fr] gap-3 rounded-lg bg-surface-2 px-3 py-2 text-[12.5px]">
            <div>
              <dt className="text-muted">Version</dt>
              <dd>
                <VersionText version={a.latest_version} draft="—" />
              </dd>
            </div>
            <div>
              <dt className="text-muted">Tokens 30d</dt>
              <dd>
                <Tokens costs={costs} id={a.id} compact />
              </dd>
            </div>
            <div>
              <dt className="text-muted">Cost 30d</dt>
              <dd>
                <Cost costs={costs} id={a.id} />
              </dd>
            </div>
          </dl>
          {showShare ? <AgentShareAction agent={a} /> : null}
        </li>
      ))}
    </ul>
  );
}

function AgentProviderIcon({ agent, className }: { agent: Agent; className?: string }) {
  const provider = providerForAgent(agent.kind, agent.provider);
  return provider ? (
    <ProviderIcon provider={provider} className={cn("shrink-0", className)} />
  ) : null;
}
