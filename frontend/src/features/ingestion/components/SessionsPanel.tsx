import { ChevronDown, ChevronRight } from "lucide-react";
import { useId, useState } from "react";
import { Link } from "react-router";
import { CostValue } from "@/components/domain/Cost";
import { ProviderIcon } from "@/components/domain/ProviderIcon";
import { Pagination } from "@/components/ui/Pagination";
import { Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { Tabs } from "@/components/ui/Tabs";
import { groupPricing, primaryCost, sinceWindow, useCostGroups } from "@/features/finops/api";
import { formatCount, formatDateTime } from "@/lib/format";
import { useCursor, useSearchState } from "@/lib/hooks/useSearchState";
import { providerForTool } from "@/lib/providers";
import {
  SOURCE_KIND_LABEL,
  tokenTotal,
  useIngestedSessions,
  useSessionProjects,
  type IngestedSession,
  type SessionProject,
} from "../api";
import { ProjectCost, ProjectMemberCost, useProjectCosts } from "./projectCosts";

const DEFAULTS = { kind: "", mapped: "", owner: "mine" };
const VIEW_KEY = "agentos:ingestion:sessions-view";
type Names = Map<string, string> | undefined;
type Filters = typeof DEFAULTS & { projectKey?: string };

export function SessionsPanel({ names }: { names: Names }) {
  const [s, set] = useSearchState(DEFAULTS);
  const navigation = useCursor();
  const [view, setView] = useState<"list" | "project">(() => {
    try {
      return localStorage.getItem(VIEW_KEY) === "project" ? "project" : "list";
    } catch {
      return "list";
    }
  });
  return (
    <Panel aria-labelledby="imported-sessions">
      <PanelHeader
        id="imported-sessions"
        title="Imported sessions"
        subtitle="Metadata, token usage and estimated cost only"
      />
      <div className="flex flex-wrap items-end justify-between gap-2 px-4 pt-1">
        <Tabs
          label="Session source"
          value={s.kind || "all"}
          onValueChange={(v) => set({ kind: v === "all" ? "" : v })}
          items={[
            { value: "all", label: "All" },
            { value: "claude_code", label: "Claude Code" },
            { value: "codex", label: "Codex" },
            { value: "copilot", label: "Copilot CLI" },
          ]}
        />
        <div className="flex flex-wrap gap-2 pb-2">
          <Segmented
            label="Whose sessions"
            value={s.owner === "all" ? "all" : "mine"}
            onChange={(owner) => set({ owner })}
            items={[
              { value: "mine", label: "Mine" },
              { value: "all", label: "All" },
            ]}
          />
          <Segmented
            label="Session view"
            value={view}
            onChange={(value) => {
              setView(value);
              try {
                localStorage.setItem(VIEW_KEY, value);
              } catch {
                // The toggle also works when browser storage is unavailable.
              }
            }}
            items={[
              { value: "list", label: "List" },
              { value: "project", label: "By project" },
            ]}
          />
        </div>
      </div>
      {view === "project" ? (
        <ProjectGroups key={JSON.stringify(s)} filters={s} names={names} />
      ) : (
        <SessionList filters={s} names={names} navigation={navigation} />
      )}
    </Panel>
  );
}

function useLocalCursor() {
  const [trail, setTrail] = useState<string[]>([]);
  return {
    cursor: trail.at(-1) ?? null,
    hasPrevious: trail.length > 0,
    next: (cursor: string) => setTrail((history) => [...history, cursor]),
    previous: () => setTrail((history) => history.slice(0, -1)),
  };
}

function EmptySessions({ owner }: { owner: string }) {
  return owner === "all" ? (
    <EmptyState title="No sessions imported yet" compact />
  ) : (
    <EmptyState title="No sessions imported for you yet" compact>
      Sessions from your machine folders and the sources you add appear here. Choose All to see
      everyone&apos;s.
    </EmptyState>
  );
}

function ProjectGroups({ filters, names }: { filters: Filters; names: Names }) {
  const { cursor, hasPrevious, next, previous } = useLocalCursor();
  const projects = useSessionProjects(filters, cursor);
  const costs = useProjectCosts(projects.data?.items ?? []);
  return (
    <QueryView
      query={projects}
      moduleName="Ingestion"
      compact
      loading={<LoadingState rows={5} />}
      isEmpty={(d) => d.items.length === 0}
      empty={<EmptySessions owner={filters.owner} />}
    >
      {(data) => (
        <>
          <ul className="divide-y divide-line border-t border-line">
            {data.items.map((group) => (
              <ProjectGroup
                key={group.project_key ?? "none"}
                group={group}
                filters={filters}
                names={names}
                costs={costs}
              />
            ))}
          </ul>
          <Pagination
            summary="Projects, most recent activity first"
            hasPrevious={hasPrevious}
            nextCursor={data.next_cursor}
            onPrevious={previous}
            onNext={next}
          />
        </>
      )}
    </QueryView>
  );
}

function ProjectGroup({
  group,
  filters,
  names,
  costs,
}: {
  group: SessionProject;
  filters: Filters;
  names: Names;
  costs: ReturnType<typeof useProjectCosts>;
}) {
  const [expanded, setExpanded] = useState(false);
  const id = useId();
  const navigation = useLocalCursor();
  const label = group.label ?? "No project";
  const total = tokenTotal(group.tokens);
  return (
    <li>
      <div className="flex flex-wrap items-start justify-between gap-x-6 gap-y-2 px-4 py-3">
        <div>
          <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
            <h3>
              <button
                type="button"
                aria-expanded={expanded}
                aria-controls={id}
                onClick={() => setExpanded(!expanded)}
                className="flex items-center gap-1.5 rounded-sm text-left font-medium hover:underline"
              >
                {expanded ? (
                  <ChevronDown size={16} aria-hidden />
                ) : (
                  <ChevronRight size={16} aria-hidden />
                )}
                {label}
              </button>
            </h3>
            {group.members.map(({ kind }) => (
              <span key={kind} title={SOURCE_KIND_LABEL[kind]}>
                <ProviderIcon provider={providerForTool(kind)} />
                <span className="sr-only">{SOURCE_KIND_LABEL[kind]}</span>
              </span>
            ))}
            {group.project_key && (
              <Link
                to={`/ingestion/projects/${encodeURIComponent(group.project_key)}`}
                aria-label={`Open project ${label}`}
                className="text-xs text-muted underline hover:text-fg"
              >
                Open project
              </Link>
            )}
          </div>
          {(group.repository || group.branch) && (
            <div className="code mt-1 pl-5 text-xs text-muted">
              {[group.repository, group.branch].filter(Boolean).join(" · ")}
            </div>
          )}
        </div>
        <dl className="flex flex-wrap gap-x-5 gap-y-1 text-xs">
          <div>
            <dt className="text-muted">Sessions</dt>
            <dd className="num">{formatCount(group.session_count)}</dd>
          </div>
          <div>
            <dt className="text-muted">Tokens</dt>
            <dd className="num">
              {total === null ? (group.first_usage_at ? "Not reported" : "—") : formatCount(total)}
            </dd>
          </div>
          <div>
            <dt className="text-muted">Cost</dt>
            <dd>
              <ProjectCost group={group} costs={costs} />
            </dd>
          </div>
          <div>
            <dt className="text-muted">Last activity (UTC)</dt>
            <dd className="num">
              <time dateTime={group.last_activity_at}>
                {formatDateTime(group.last_activity_at)}
              </time>
            </dd>
          </div>
        </dl>
      </div>
      <div id={id} hidden={!expanded}>
        {expanded && (
          <SessionList
            filters={{ ...filters, projectKey: group.project_key ?? "none" }}
            names={names}
            navigation={navigation}
            label={`Sessions for ${label}`}
            projectCosts={costs}
          />
        )}
      </div>
    </li>
  );
}

function SessionList({
  filters,
  names,
  navigation,
  label = "Imported sessions",
  projectCosts,
}: {
  filters: Filters;
  names: Names;
  navigation: ReturnType<typeof useCursor>;
  label?: string;
  projectCosts?: ReturnType<typeof useProjectCosts>;
}) {
  const { cursor, hasPrevious, next, previous } = navigation;
  const sessions = useIngestedSessions(filters, cursor);
  const oldest = (sessions.data?.items ?? [])
    .map((x) => x.started_at)
    .filter((at): at is string => at !== null)
    .sort()[0];
  const costs = useCostGroups("session", projectCosts ? null : sinceWindow(oldest), filters.kind);
  return (
    <QueryView
      query={sessions}
      moduleName="Ingestion"
      compact
      loading={<LoadingState rows={5} />}
      isEmpty={(d) => d.items.length === 0}
      empty={<EmptySessions owner={filters.owner} />}
    >
      {(data) => (
        <>
          <Table label={label}>
            <thead>
              <tr>
                <TH>Started (UTC)</TH>
                <TH>Platform</TH>
                <TH>Project</TH>
                <TH className="hidden md:table-cell">Agent</TH>
                <TH className="hidden lg:table-cell">Models</TH>
                <TH align="right" className="hidden md:table-cell">
                  Messages
                </TH>
                <TH align="right" className="hidden lg:table-cell">
                  Tool calls
                </TH>
                <TH align="right" className="hidden sm:table-cell">
                  Tokens
                </TH>
                <TH align="right">Cost</TH>
              </tr>
            </thead>
            <tbody>
              {data.items.map((x) => (
                <TR key={x.id}>
                  <TD className="whitespace-nowrap">
                    <Link to={`/ingestion/sessions/${x.id}`} className="hover:underline">
                      {x.started_at ? formatDateTime(x.started_at) : "Not started"}
                    </Link>
                  </TD>
                  <TD>
                    <span className="inline-flex items-center gap-1.5">
                      <ProviderIcon provider={providerForTool(x.kind)} className="shrink-0" />
                      {SOURCE_KIND_LABEL[x.kind]}
                    </span>
                  </TD>
                  <TD className="code text-xs">{x.project_label ?? "—"}</TD>
                  <TD className="hidden md:table-cell">
                    {x.agent_id ? (
                      <Link to={`/registry/${x.agent_id}`} className="hover:underline">
                        {names?.get(x.agent_id) ?? "Agent"}
                      </Link>
                    ) : (
                      <span className="text-muted">Unmapped</span>
                    )}
                  </TD>
                  <TD className="code hidden text-xs lg:table-cell">{x.models.join(", ")}</TD>
                  <TD align="right" className="num hidden md:table-cell">
                    {formatCount(x.message_count)}
                  </TD>
                  <TD align="right" className="num hidden lg:table-cell">
                    {formatCount(x.tool_call_count)}
                  </TD>
                  <TD align="right" className="num hidden sm:table-cell">
                    <SessionTokens session={x} />
                  </TD>
                  <TD align="right">
                    {projectCosts ? (
                      <ProjectMemberCost
                        members={[{ kind: x.kind, session_ids: [x.session_id] }]}
                        hasUsage={x.usage_record_count > 0}
                        costs={projectCosts}
                      />
                    ) : (
                      <SessionCost session={x} costs={costs} />
                    )}
                  </TD>
                </TR>
              ))}
            </tbody>
          </Table>
          <Pagination
            summary="Sessions, newest first"
            hasPrevious={hasPrevious}
            nextCursor={data.next_cursor}
            onPrevious={previous}
            onNext={next}
          />
        </>
      )}
    </QueryView>
  );
}

function SessionTokens({ session }: { session: IngestedSession }) {
  if (session.usage_record_count === 0) return <span className="text-muted">—</span>;
  const total = tokenTotal(session.tokens);
  return total === null ? <span className="text-muted">Not reported</span> : formatCount(total);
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
