import { FileJson, LayoutGrid, List, Plus } from "lucide-react";
import { useCallback } from "react";
import { Link } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { AgentStatusPill, SourceLabel, VersionText } from "@/components/domain/Agent";
import { CostValue } from "@/components/domain/Cost";
import { ProviderIcon } from "@/components/domain/ProviderIcon";
import { Person } from "@/components/ui/Avatar";
import { Button, ButtonLink } from "@/components/ui/Button";
import { cn } from "@/components/ui/cn";
import { FilterSelect, SearchInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { Panel } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { Tabs } from "@/components/ui/Tabs";
import { groupPricing, primaryCost, tokenSum, type CostGroup } from "@/features/finops/api";
import { usePeopleDirectory } from "@/features/identity/api";
import { useSession } from "@/lib/auth/session";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatCount } from "@/lib/format";
import { useCursor, useSearchState } from "@/lib/hooks/useSearchState";
import { useSearchText } from "@/lib/hooks/useSearchText";
import { providerForAgent } from "@/lib/providers";
import { useTheme } from "@/styles/ThemeProvider";
import {
  LIFECYCLE_LABEL,
  VISIBILITY_LABEL,
  useAgentCosts,
  useAgents,
  useAgentTeams,
  type Agent,
  type AgentLifecycle,
  type Visibility,
} from "../api";
import { DiscoveredTools } from "./DiscoveredTools";
import { CloudAgents } from "./CloudAgents";
import { AgentShareAction } from "./AgentMarketplacePanel";

const DEFAULTS: Record<"q" | "tab" | "team" | "lifecycle" | "visibility" | "view", string> = {
  q: "",
  tab: "all",
  team: "",
  lifecycle: "",
  visibility: "",
  view: "",
};

const KINDS = ["native", "external", "partner"];

type Costs = { enabled: boolean; costs: Map<string, CostGroup> };

export function RegistryPage() {
  const [s, set] = useSearchState(DEFAULTS);
  const { cursor, hasPrevious, next, previous } = useCursor();
  const { theme } = useTheme();
  const { me } = useSession();
  const view = (s.view || theme.discoveryView) === "cards" ? "cards" : "table";
  const canWrite = useCan("registry.agents.register");
  const canImport = useCan("registry.imports.manage");
  const canReadMarketplace = useCan("marketplace.listings.read");
  const showShare = s.tab === "mine" && canReadMarketplace;
  const commitQuery = useCallback((q: string) => set({ q }), [set]);
  const [text, setText] = useSearchText(s.q, commitQuery);
  const teams = useAgentTeams();
  const costs = useAgentCosts();
  const agents = useAgents({
    q: s.q,
    kind: KINDS.includes(s.tab) ? s.tab : "",
    owner_id: s.tab === "mine" ? (me?.user.id ?? "") : "",
    team: s.team,
    lifecycle: s.lifecycle,
    visibility: s.visibility,
    cursor,
  });
  const filtered = Boolean(s.q || s.team || s.lifecycle || s.visibility || s.tab !== "all");

  return (
    <PageFrame title="Registry">
      <PageHeader
        eyebrow="Agent catalog"
        title="Registry"
        description="Every agent your organization runs, built in Studio or registered from elsewhere."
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
      {s.tab === "all" || s.tab === "mine" ? <DiscoveredTools /> : null}
      {s.tab === "mine" ? <CloudAgents /> : null}
      <div role="search" aria-label="Filter agents" className="flex flex-wrap items-center gap-2">
        <SearchInput
          label="Filter agents"
          placeholder="Filter by name, capability or tag"
          value={text}
          onChange={(e) => setText(e.target.value)}
          className="w-full sm:w-80"
        />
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
                      set({ q: "", tab: "all", team: "", lifecycle: "", visibility: "" })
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
    </PageFrame>
  );
}

function Tokens({ costs, id }: { costs: Costs; id: string }) {
  const group = costs.costs.get(id);
  if (!costs.enabled || !group) return <span className="text-muted">—</span>;
  return <span className="num">{formatCount(tokenSum(group.tokens))}</span>;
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
          className="flex min-w-0 flex-col gap-3 rounded-lg border border-line bg-surface p-4"
        >
          <div className="flex items-start gap-2">
            <AgentProviderIcon agent={a} className="mt-0.5" />
            <Link
              to={`/registry/${a.id}`}
              className="min-w-0 flex-1 font-semibold text-fg hover:underline"
            >
              {a.name}
            </Link>
            <AgentStatusPill lifecycle={a.lifecycle} />
          </div>
          <p className="line-clamp-2 text-[13px] text-fg-2">{a.description}</p>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12.5px]">
            <SourceLabel kind={a.kind} protocol={a.protocol} />
            <span className="text-fg-2">
              {people(a.owner_id)}
              {a.team ? ` · ${a.team}` : ""}
            </span>
          </div>
          <dl className="mt-auto grid grid-cols-3 gap-2 border-t border-line-soft pt-3 text-[12.5px]">
            <div>
              <dt className="text-muted">Version</dt>
              <dd>
                <VersionText version={a.latest_version} />
              </dd>
            </div>
            <div>
              <dt className="text-muted">Tokens 30d</dt>
              <dd>
                <Tokens costs={costs} id={a.id} />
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
