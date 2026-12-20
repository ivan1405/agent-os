import { useEffect, useState, type FormEvent } from "react";
import { Link, useParams } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { CostValue } from "@/components/domain/Cost";
import { ProviderIcon } from "@/components/domain/ProviderIcon";
import { Chip } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Select, TextInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { KeyValues, Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";
import { groupPricing, primaryCost, sinceWindow, useCostGroups } from "@/features/finops/api";
import { useAgentNames } from "@/features/registry/api";
import { errorMessage } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatCount, formatDateTime, formatRelative } from "@/lib/format";
import { providerForTool } from "@/lib/providers";
import {
  SOURCE_KIND_LABEL,
  tokenTotal,
  useIngestedSessions,
  useProject,
  useSetProjectMapping,
  type IngestedSession,
  type ProjectDetail,
} from "../api";

const TOKEN_ROWS = [
  ["input_uncached", "Input (uncached)"],
  ["cache_read", "Cache read"],
  ["cache_write", "Cache write"],
  ["output", "Output"],
  ["reasoning", "Reasoning"],
] as const;

/** Exact decimal addition for FinOps decimal strings (avoids floating-point drift). */
function sumDecimalStrings(amounts: string[]): string {
  const scale = amounts.reduce((max, raw) => {
    const dot = raw.indexOf(".");
    return Math.max(max, dot < 0 ? 0 : raw.length - dot - 1);
  }, 0);
  const total = amounts.reduce((acc, raw) => {
    const negative = raw.startsWith("-");
    const clean = negative ? raw.slice(1) : raw;
    const [whole = "0", frac = ""] = clean.split(".");
    const scaled = BigInt(whole + frac.padEnd(scale, "0"));
    return acc + (negative ? -scaled : scaled);
  }, 0n);
  if (scale === 0) return total.toString();
  const negative = total < 0n;
  const digits = (negative ? -total : total).toString().padStart(scale + 1, "0");
  const whole = digits.slice(0, -scale);
  const frac = digits.slice(-scale);
  return `${negative ? "-" : ""}${whole}.${frac}`;
}

export function ProjectDetailPage() {
  const { projectKey = "" } = useParams();
  const project = useProject(projectKey);
  const title = project.data ? (project.data.alias ?? project.data.label) : "Project";
  return (
    <PageFrame title={title} crumb={project.data ? title : undefined}>
      <QueryView
        query={project}
        moduleName="Ingestion"
        loading={<LoadingState label="Loading project" rows={6} />}
      >
        {(p) => <ProjectView project={p} />}
      </QueryView>
    </PageFrame>
  );
}

function ProjectView({ project: p }: { project: ProjectDetail }) {
  const names = useAgentNames(useCan("registry.agents.read"));
  const canMap = useCan("ingestion.mappings.manage");
  const mapping = useSetProjectMapping();
  const toast = useToast();
  const [aliasDraft, setAliasDraft] = useState(p.alias ?? "");
  const [cursor, setCursor] = useState<string | null>(null);
  const [history, setHistory] = useState<(string | null)[]>([]);

  useEffect(() => {
    setAliasDraft(p.alias ?? "");
  }, [p.project_key, p.alias]);

  const sessions = useIngestedSessions({ kind: "", mapped: "", projectKey: p.project_key }, cursor);
  const costs = useCostGroups("session", sinceWindow(p.first_seen_at), p.kind);
  const total = tokenTotal(p.tokens);
  const platformLabel = SOURCE_KIND_LABEL[p.kind];
  const agents = [...(names.data ?? [])].sort((a, b) => a[1].localeCompare(b[1]));
  const trimmedAlias = aliasDraft.trim();
  const aliasChanged = (trimmedAlias || null) !== p.alias;

  function saveAlias(e: FormEvent) {
    e.preventDefault();
    mapping.mutate(
      { projectKey: p.project_key, alias: trimmedAlias || null },
      {
        onSuccess: () => toast.success(trimmedAlias ? "Alias saved." : "Alias cleared."),
        onError: (err) => toast.error(errorMessage(err)),
      },
    );
  }

  return (
    <>
      <PageHeader
        title={p.alias ?? p.label}
        description={
          p.alias
            ? `${platformLabel} project · derived from ${p.label}`
            : `${platformLabel} project · derived display metadata, token usage and estimated cost`
        }
        meta={<span className="code text-xs">{p.project_key}</span>}
      />
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_380px]">
        <Panel aria-labelledby="project-summary">
          <PanelHeader id="project-summary" title="Project" />
          <KeyValues
            className="p-4"
            items={[
              {
                label: "Platform",
                value: (
                  <span className="inline-flex items-center gap-1.5">
                    <ProviderIcon provider={providerForTool(p.kind)} decorative />
                    {platformLabel}
                  </span>
                ),
              },
              {
                label: "Derived name",
                value: <span className="code">{p.label}</span>,
              },
              {
                label: "Alias",
                value: canMap ? (
                  <form onSubmit={saveAlias} className="flex flex-wrap items-center gap-2">
                    <TextInput
                      aria-label="Project alias"
                      value={aliasDraft}
                      onChange={(e) => setAliasDraft(e.target.value)}
                      placeholder="Optional custom name"
                      maxLength={60}
                      className="max-w-xs"
                    />
                    <Button
                      type="submit"
                      size="sm"
                      variant="secondary"
                      disabled={!aliasChanged || mapping.isPending}
                    >
                      Save
                    </Button>
                    {p.alias && (
                      <Button
                        type="button"
                        size="sm"
                        variant="ghost"
                        disabled={mapping.isPending}
                        onClick={() =>
                          mapping.mutate(
                            { projectKey: p.project_key, alias: null },
                            {
                              onSuccess: () => toast.success("Alias cleared."),
                              onError: (err) => toast.error(errorMessage(err)),
                            },
                          )
                        }
                      >
                        Clear
                      </Button>
                    )}
                  </form>
                ) : (
                  (p.alias ?? <span className="text-muted">—</span>)
                ),
              },
              {
                label: "Repository",
                value: p.repository ? (
                  <span className="code">
                    {p.remote_host ? `${p.remote_host}/${p.repository}` : p.repository}
                  </span>
                ) : (
                  <span className="text-muted">—</span>
                ),
              },
              {
                label: "Branch",
                value: p.branch ? <Chip>{p.branch}</Chip> : <span className="text-muted">—</span>,
              },
              {
                label: "Mapped agent",
                value: canMap ? (
                  <div className="flex flex-wrap items-center gap-2">
                    <Select
                      aria-label={`Agent for ${p.alias ?? p.label}`}
                      value={p.agent_id ?? ""}
                      disabled={mapping.isPending}
                      onChange={(e) =>
                        mapping.mutate(
                          { projectKey: p.project_key, agentId: e.target.value || null },
                          {
                            onSuccess: () => toast.success("Mapping saved."),
                            onError: (err) => toast.error(errorMessage(err)),
                          },
                        )
                      }
                    >
                      <option value="">Unmapped</option>
                      {agents.map(([id, name]) => (
                        <option key={id} value={id}>
                          {name}
                        </option>
                      ))}
                    </Select>
                    {p.agent_id && (
                      <Link
                        to={`/registry/${p.agent_id}`}
                        className="text-xs text-muted hover:underline"
                      >
                        View agent
                      </Link>
                    )}
                  </div>
                ) : p.agent_id ? (
                  <Link to={`/registry/${p.agent_id}`} className="hover:underline">
                    {names.data?.get(p.agent_id) ?? "Agent"}
                  </Link>
                ) : (
                  <span className="text-muted">Unmapped</span>
                ),
              },
              { label: "Sessions", value: formatCount(p.session_count) },
              { label: "Messages", value: formatCount(p.message_count) },
              { label: "Tool calls", value: formatCount(p.tool_call_count) },
              {
                label: "First seen (UTC)",
                value: p.first_seen_at ? formatDateTime(p.first_seen_at) : "—",
              },
              {
                label: "Last seen (UTC)",
                value: p.last_seen_at ? formatDateTime(p.last_seen_at) : "—",
              },
              {
                label: "Models",
                value: p.models.length ? (
                  <span className="flex flex-wrap gap-1">
                    {p.models.map((m) => (
                      <Chip key={m}>{m}</Chip>
                    ))}
                  </span>
                ) : (
                  "—"
                ),
              },
              {
                label: "Tools used",
                value: p.tool_names.length ? (
                  <span className="flex flex-wrap gap-1">
                    {p.tool_names.map((t) => (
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
        <Panel aria-labelledby="project-usage">
          <PanelHeader
            id="project-usage"
            title="Tokens and cost"
            subtitle={`${formatCount(p.usage_record_count)} usage records`}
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
                    {p.tokens[key] === null ? (
                      <span className="text-muted">Not reported</span>
                    ) : (
                      formatCount(p.tokens[key])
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
                  <ProjectCost project={p} costs={costs} />
                </TD>
              </TR>
            </tbody>
          </Table>
        </Panel>
      </div>

      <Panel aria-labelledby="project-sessions" className="mt-4">
        <PanelHeader
          id="project-sessions"
          title="Sessions"
          subtitle={`${formatCount(p.session_count)} imported sessions for this project`}
        />
        <QueryView
          query={sessions}
          moduleName="Ingestion"
          compact
          loading={<LoadingState rows={4} />}
          isEmpty={(d) => d.items.length === 0}
          empty={<EmptyState title="No sessions yet" compact />}
        >
          {(data) => (
            <>
              <Table label="Project sessions">
                <thead>
                  <tr>
                    <TH>Session</TH>
                    <TH>Started</TH>
                    <TH>Models</TH>
                    <TH align="right">Messages</TH>
                    <TH align="right">Tokens</TH>
                    <TH align="right">Cost</TH>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((s) => {
                    const sessionTokens = tokenTotal(s.tokens);
                    return (
                      <TR key={s.id}>
                        <TD>
                          <Link
                            to={`/ingestion/sessions/${s.id}`}
                            className="code text-xs hover:underline"
                          >
                            {s.session_id}
                          </Link>
                        </TD>
                        <TD className="text-xs text-muted">
                          {s.started_at ? formatRelative(s.started_at) : "—"}
                        </TD>
                        <TD>
                          {s.models.length ? (
                            <span className="flex flex-wrap gap-1">
                              {s.models.map((m) => (
                                <Chip key={m}>{m}</Chip>
                              ))}
                            </span>
                          ) : (
                            "—"
                          )}
                        </TD>
                        <TD align="right" className="num">
                          {formatCount(s.message_count)}
                        </TD>
                        <TD align="right" className="num">
                          {sessionTokens === null ? "—" : formatCount(sessionTokens)}
                        </TD>
                        <TD align="right">
                          <SessionRowCost session={s} costs={costs} />
                        </TD>
                      </TR>
                    );
                  })}
                </tbody>
              </Table>
              <Pagination
                summary={`${data.items.length} shown`}
                hasPrevious={history.length > 0}
                nextCursor={data.next_cursor}
                onPrevious={() => {
                  const prev = history.at(-1) ?? null;
                  setHistory((h) => h.slice(0, -1));
                  setCursor(prev);
                }}
                onNext={(next) => {
                  setHistory((h) => [...h, cursor]);
                  setCursor(next);
                }}
              />
            </>
          )}
        </QueryView>
      </Panel>
    </>
  );
}

function ProjectCost({
  project,
  costs,
}: {
  project: ProjectDetail;
  costs: ReturnType<typeof useCostGroups>;
}) {
  if (project.usage_record_count === 0) return <span className="text-muted">—</span>;
  if (!costs.enabled) return <span className="text-muted">Unavailable</span>;
  const matched = project.session_ids
    .map((id) => costs.groups.get(id))
    .filter((g): g is NonNullable<typeof g> => g !== undefined);
  if (matched.length === 0) return <span className="text-muted">—</span>;

  const byCurrency = new Map<string, string[]>();
  let records = 0;
  let estimated = 0;
  let providerReported = 0;
  let missingRate = 0;
  for (const group of matched) {
    records += group.records;
    estimated += group.estimated_records;
    providerReported += group.provider_reported_records;
    missingRate += group.missing_rate_records;
    for (const entry of group.costs) {
      const list = byCurrency.get(entry.currency) ?? [];
      list.push(entry.total);
      byCurrency.set(entry.currency, list);
    }
  }
  const primary = [...byCurrency.entries()][0];
  const amount = primary ? sumDecimalStrings(primary[1]) : null;
  const currency = primary?.[0] ?? "USD";
  const status = groupPricing({
    records,
    estimated_records: estimated,
    provider_reported_records: providerReported,
    missing_rate_records: missingRate,
  });
  return <CostValue cost={amount} currency={currency} status={status} unmeteredLabel="Unpriced" />;
}

function SessionRowCost({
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
