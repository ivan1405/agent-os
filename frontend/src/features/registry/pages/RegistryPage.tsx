import { FileJson, LayoutGrid, List, Plus } from "lucide-react";
import { useCallback } from "react";
import { Link } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { AgentStatusPill, ChannelChips, SourceLabel, VersionText } from "@/components/domain/Agent";
import { CostValue } from "@/components/domain/Cost";
import { Person } from "@/components/ui/Avatar";
import { Button, ButtonLink } from "@/components/ui/Button";
import { FilterSelect, SearchInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { Panel } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { Tabs } from "@/components/ui/Tabs";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatCount } from "@/lib/format";
import { useCursor, useSearchState } from "@/lib/hooks/useSearchState";
import { useSearchText } from "@/lib/hooks/useSearchText";
import { useTheme } from "@/styles/ThemeProvider";
import {
  STATUS_LABEL,
  useAgentFacets,
  useAgents,
  type AgentStatus,
  type AgentSummary,
} from "../api";

const DEFAULTS: Record<
  "q" | "tab" | "team" | "status" | "channel" | "provider" | "sort" | "view",
  string
> = {
  q: "",
  tab: "all",
  team: "",
  status: "",
  channel: "",
  provider: "",
  sort: "",
  view: "",
};

const SORTS = [
  { value: "name", label: "Name" },
  { value: "-runs", label: "Most runs" },
  { value: "-cost", label: "Highest cost" },
  { value: "-updated", label: "Recently updated" },
];

export function RegistryPage() {
  const [s, set] = useSearchState(DEFAULTS);
  const { cursor, hasPrevious, next, previous } = useCursor();
  const { theme } = useTheme();
  const view = (s.view || theme.discoveryView) === "cards" ? "cards" : "table";
  const canWrite = useCan("registry.agents.register");
  const commitQuery = useCallback((q: string) => set({ q }), [set]);
  const [text, setText] = useSearchText(s.q, commitQuery);
  const facets = useAgentFacets();
  const agents = useAgents({ ...s, cursor });
  const filtered = Boolean(s.q || s.team || s.status || s.channel || s.provider || s.tab !== "all");
  const counts = facets.data?.counts;

  return (
    <PageFrame title="Registry">
      <PageHeader
        title="Registry"
        description="Every agent your organization runs, built in Studio or registered from elsewhere."
        actions={
          canWrite ? (
            <>
              <ButtonLink to="/registry/import" icon={<FileJson aria-hidden="true" />}>
                Import Agent Card
              </ButtonLink>
              <ButtonLink to="/registry/new" variant="primary" icon={<Plus aria-hidden="true" />}>
                Register agent
              </ButtonLink>
            </>
          ) : null
        }
      />
      <Tabs
        label="Agent source"
        value={s.tab}
        onValueChange={(tab) => set({ tab })}
        items={[
          { value: "all", label: "All", count: counts?.all },
          { value: "native", label: "Native", count: counts?.native },
          { value: "external", label: "External", count: counts?.external },
          { value: "partner", label: "Partner", count: counts?.partner },
          { value: "mine", label: "Owned by me", count: counts?.mine },
        ]}
      />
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
          options={(facets.data?.teams ?? []).map((t) => ({ value: t, label: t }))}
        />
        <FilterSelect
          label="Status"
          value={s.status}
          onChange={(status) => set({ status })}
          options={(Object.keys(STATUS_LABEL) as AgentStatus[]).map((v) => ({
            value: v,
            label: STATUS_LABEL[v],
          }))}
        />
        <FilterSelect
          label="Channel"
          value={s.channel}
          onChange={(channel) => set({ channel })}
          options={(facets.data?.channels ?? []).map((c) => ({ value: c.id, label: c.name }))}
        />
        <FilterSelect
          label="Provider"
          value={s.provider}
          onChange={(provider) => set({ provider })}
          options={(facets.data?.providers ?? []).map((p) => ({ value: p, label: p }))}
        />
        <FilterSelect
          label="Sort"
          value={s.sort}
          onChange={(sort) => set({ sort })}
          options={SORTS}
          allLabel="Default"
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
                      set({ q: "", tab: "all", team: "", status: "", channel: "", provider: "" })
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
                Build one in Studio or register an agent that runs elsewhere.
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
                  {data.total !== undefined
                    ? `${formatCount(data.total)} agents`
                    : `${data.items.length} agents on this page`}
                  {" · "}runs and estimated cost over the last 30 days, USD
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
              <AgentTable agents={data.items} />
              {footer}
            </Panel>
          ) : (
            <div className="flex flex-col gap-3" aria-busy={agents.isFetching || undefined}>
              <AgentCards agents={data.items} />
              <Panel>{footer}</Panel>
            </div>
          );
        }}
      </QueryView>
    </PageFrame>
  );
}

function AgentTable({ agents }: { agents: AgentSummary[] }) {
  return (
    <Table label="Agents">
      <thead>
        <tr>
          <TH>Agent</TH>
          <TH className="hidden lg:table-cell">Source</TH>
          <TH className="hidden md:table-cell">Owner</TH>
          <TH>Status</TH>
          <TH className="hidden xl:table-cell">Version</TH>
          <TH className="hidden lg:table-cell">Channels</TH>
          <TH align="right" className="hidden sm:table-cell">
            Runs 30d
          </TH>
          <TH align="right">Cost 30d</TH>
        </tr>
      </thead>
      <tbody>
        {agents.map((a) => (
          <TR key={a.id}>
            <TD className="max-w-[340px]">
              <Link to={`/registry/${a.id}`} className="font-semibold text-fg hover:underline">
                {a.name}
              </Link>
              <p className="truncate text-[12.5px] text-muted">{a.description}</p>
            </TD>
            <TD className="hidden lg:table-cell">
              <SourceLabel source={a.source} protocol={a.protocol} />
            </TD>
            <TD className="hidden md:table-cell">
              <Person name={a.owner.name} detail={a.owner.team} />
            </TD>
            <TD>
              <AgentStatusPill status={a.status} />
            </TD>
            <TD className="hidden xl:table-cell">
              <VersionText version={a.latest_version} />
            </TD>
            <TD className="hidden lg:table-cell">
              <ChannelChips channels={a.channels} max={2} />
            </TD>
            <TD align="right" className="num hidden sm:table-cell">
              {a.usage_30d ? formatCount(a.usage_30d.runs) : <span className="text-muted">—</span>}
            </TD>
            <TD align="right">
              {a.usage_30d ? (
                <CostValue cost={a.usage_30d.cost} status={a.usage_30d.pricing_status} />
              ) : (
                <span className="text-muted">Unavailable</span>
              )}
            </TD>
          </TR>
        ))}
      </tbody>
    </Table>
  );
}

function AgentCards({ agents }: { agents: AgentSummary[] }) {
  return (
    <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" aria-label="Agents">
      {agents.map((a) => (
        <li
          key={a.id}
          className="flex min-w-0 flex-col gap-3 rounded-lg border border-line bg-surface p-4"
        >
          <div className="flex items-start gap-2">
            <Link
              to={`/registry/${a.id}`}
              className="min-w-0 flex-1 font-semibold text-fg hover:underline"
            >
              {a.name}
            </Link>
            <AgentStatusPill status={a.status} />
          </div>
          <p className="line-clamp-2 text-[13px] text-fg-2">{a.description}</p>
          <div className="flex flex-wrap items-center gap-x-4 gap-y-1 text-[12.5px]">
            <SourceLabel source={a.source} protocol={a.protocol} />
            <span className="text-fg-2">
              {a.owner.name} · {a.owner.team}
            </span>
          </div>
          <ChannelChips channels={a.channels} />
          <dl className="mt-auto grid grid-cols-3 gap-2 border-t border-line-soft pt-3 text-[12.5px]">
            <div>
              <dt className="text-muted">Version</dt>
              <dd>
                <VersionText version={a.latest_version} />
              </dd>
            </div>
            <div>
              <dt className="text-muted">Runs 30d</dt>
              <dd className="num">{a.usage_30d ? formatCount(a.usage_30d.runs) : "—"}</dd>
            </div>
            <div>
              <dt className="text-muted">Cost 30d</dt>
              <dd>
                {a.usage_30d ? (
                  <CostValue cost={a.usage_30d.cost} status={a.usage_30d.pricing_status} />
                ) : (
                  "—"
                )}
              </dd>
            </div>
          </dl>
        </li>
      ))}
    </ul>
  );
}
