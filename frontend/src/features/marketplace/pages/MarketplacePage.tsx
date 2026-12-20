import { Play, Plus, Rocket } from "lucide-react";
import { useCallback, useState, type FormEvent } from "react";
import { Link } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { SourceLabel } from "@/components/domain/Agent";
import { Chip, SimulatedTag, StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { CodeBlock } from "@/components/ui/CodeBlock";
import { ConfirmDialog, Dialog } from "@/components/ui/Dialog";
import { Field, FilterSelect, SearchInput, Select, TextArea } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { KeyValues, Panel } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, InlineNotice, LoadingState } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import type { AgentProtocol } from "@/features/registry/api";
import {
  RUN_STATUS_LABEL,
  RUN_STATUS_TONE,
  isTerminal,
  useRun,
  useStartRun,
} from "@/features/runtime/api";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatRelative } from "@/lib/format";
import { useCursor, useSearchState } from "@/lib/hooks/useSearchState";
import { useSearchText } from "@/lib/hooks/useSearchText";
import {
  CATEGORY_LABEL,
  useLaunchListing,
  useListableAgents,
  useListings,
  usePublishListing,
  useWithdrawListing,
  type Category,
  type LaunchHandoff,
  type Listing,
} from "../api";

const DEFAULTS: Record<"q" | "category" | "kind", string> = { q: "", category: "", kind: "" };

const protocolOf = (p: string | null) =>
  p === "a2a" || p === "mcp" || p === "rest" ? (p as AgentProtocol) : null;

export function MarketplacePage() {
  const [s, set] = useSearchState(DEFAULTS);
  const { cursor, hasPrevious, next, previous } = useCursor();
  const commit = useCallback((q: string) => set({ q }), [set]);
  const [text, setText] = useSearchText(s.q, commit);
  const listings = useListings({ ...s, cursor });
  const canLaunch = useCan("marketplace.listings.launch");
  const canManage = useCan("marketplace.listings.manage");
  const withdraw = useWithdrawListing();
  const toast = useToast();
  const [listing, setListing] = useState(false);
  const [launching, setLaunching] = useState<Listing | null>(null);
  const [withdrawing, setWithdrawing] = useState<Listing | null>(null);
  const filtered = Boolean(s.q || s.category || s.kind);

  return (
    <PageFrame title="Marketplace">
      <PageHeader
        eyebrow="Agent discovery"
        title="Marketplace"
        description="Approved agents your organization offers for reuse, native and from partners."
        actions={
          canManage ? (
            <Button
              variant="primary"
              icon={<Plus aria-hidden="true" />}
              onClick={() => setListing(true)}
            >
              List an agent
            </Button>
          ) : null
        }
      />
      <div role="search" aria-label="Filter listings" className="flex flex-wrap items-center gap-2">
        <SearchInput
          label="Search the marketplace"
          placeholder="Search by name, capability or purpose"
          value={text}
          onChange={(e) => setText(e.target.value)}
          className="w-full sm:w-80"
        />
        <FilterSelect
          label="Category"
          value={s.category}
          onChange={(category) => set({ category })}
          options={(Object.keys(CATEGORY_LABEL) as Category[]).map((c) => ({
            value: c,
            label: CATEGORY_LABEL[c],
          }))}
        />
        <FilterSelect
          label="Source"
          value={s.kind}
          onChange={(kind) => set({ kind })}
          options={[
            { value: "native", label: "Native" },
            { value: "external", label: "External" },
            { value: "partner", label: "Partner" },
          ]}
        />
      </div>
      <QueryView
        query={listings}
        moduleName="Marketplace"
        loading={
          <Panel>
            <LoadingState label="Loading listings" rows={6} />
          </Panel>
        }
        isEmpty={(d) => d.items.length === 0}
        empty={
          <Panel>
            {filtered ? (
              <EmptyState
                title="Nothing matches"
                action={
                  <Button onClick={() => set({ q: "", category: "", kind: "" })}>
                    Clear filters
                  </Button>
                }
              >
                Try another search or category.
              </EmptyState>
            ) : (
              <EmptyState
                title="Nothing listed yet"
                action={
                  canManage ? (
                    <Button variant="primary" onClick={() => setListing(true)}>
                      List an agent
                    </Button>
                  ) : null
                }
              >
                Builders list approved agent versions here so others can find and launch them.
              </EmptyState>
            )}
          </Panel>
        }
      >
        {(data) => (
          <>
            <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" aria-label="Listings">
              {data.items.map((l) => {
                const version = l.offered_version?.version ?? l.version;
                return (
                  <li
                    key={l.id}
                    className="flex min-w-0 flex-col gap-3 rounded-lg border border-line bg-surface p-4"
                  >
                    <div className="flex items-start gap-2">
                      <div className="min-w-0 flex-1">
                        <h2 className="font-semibold">
                          <Link to={`/registry/${l.agent_id}`} className="hover:underline">
                            {l.agent.name}
                          </Link>
                        </h2>
                        <p className="text-xs text-fg-2">
                          {l.agent.provider ?? l.agent.team ?? "Your organization"}
                        </p>
                      </div>
                      <Chip>{CATEGORY_LABEL[l.category]}</Chip>
                    </div>
                    <p className="line-clamp-3 text-[13px] text-fg-2">{l.agent.description}</p>
                    <SourceLabel kind={l.agent.kind} protocol={protocolOf(l.agent.protocol)} />
                    <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-line-soft pt-3 text-xs text-muted">
                      <span className="code">{version ? `v${version}` : "No version"}</span>
                      {l.pinned_version ? <span>pinned</span> : <span>follows latest</span>}
                      <span>listed {formatRelative(l.published_at)}</span>
                      <span className="ml-auto inline-flex items-center gap-1">
                        {!l.available ? (
                          <StatusPill tone="warn">Unavailable</StatusPill>
                        ) : canLaunch ? (
                          <Button
                            size="sm"
                            icon={<Rocket aria-hidden="true" />}
                            onClick={() => setLaunching(l)}
                          >
                            Launch<span className="sr-only"> {l.agent.name}</span>
                          </Button>
                        ) : null}
                        {canManage ? (
                          <Button size="sm" variant="ghost" onClick={() => setWithdrawing(l)}>
                            Withdraw<span className="sr-only"> {l.agent.name}</span>
                          </Button>
                        ) : null}
                      </span>
                    </div>
                  </li>
                );
              })}
            </ul>
            <Panel>
              <Pagination
                summary={`${data.items.length} ${data.items.length === 1 ? "listing" : "listings"} on this page`}
                hasPrevious={hasPrevious}
                nextCursor={data.next_cursor}
                onPrevious={previous}
                onNext={next}
              />
            </Panel>
          </>
        )}
      </QueryView>
      {listing ? <ListAgentDialog onClose={() => setListing(false)} /> : null}
      {launching ? <LaunchDialog listing={launching} onClose={() => setLaunching(null)} /> : null}
      <ConfirmDialog
        open={withdrawing !== null}
        onOpenChange={(open) => !open && setWithdrawing(null)}
        title={`Withdraw ${withdrawing?.agent.name ?? ""}?`}
        description="It disappears from the marketplace. The agent itself is unchanged."
        confirmLabel="Withdraw listing"
        danger
        busy={withdraw.isPending}
        onConfirm={() =>
          withdrawing &&
          withdraw.mutate(withdrawing.id, {
            onSuccess: () => {
              toast.success(`${withdrawing.agent.name} withdrawn.`);
              setWithdrawing(null);
            },
            onError: (e) => {
              toast.error(errorMessage(e));
              setWithdrawing(null);
            },
          })
        }
      />
    </PageFrame>
  );
}

function ListAgentDialog({ onClose }: { onClose: () => void }) {
  const agents = useListableAgents();
  const candidates = (agents.data?.items ?? []).filter(
    (a) => a.latest_version !== null && a.listing?.status !== "published",
  );
  const [form, setForm] = useState({
    agent_id: "",
    category: "productivity" as Category,
    version: "",
  });
  const publish = usePublishListing();
  const toast = useToast();
  const errors = fieldErrors(publish.error);
  const agent = candidates.find((a) => a.id === form.agent_id);
  const latest = agent?.latest_version ?? 0;
  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!form.agent_id) return;
    publish.mutate(
      {
        agent_id: form.agent_id,
        category: form.category,
        version: form.version ? Number(form.version) : null,
      },
      {
        onSuccess: (l) => {
          toast.success(`${l.agent.name} is listed in the marketplace.`);
          onClose();
        },
      },
    );
  };
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title="List an agent"
      description="Only approved versions can be listed. A pinned version stays fixed; otherwise the listing follows the latest approved version."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            type="submit"
            form="list-agent"
            disabled={!form.agent_id}
            loading={publish.isPending}
          >
            List agent
          </Button>
        </>
      }
    >
      <form id="list-agent" onSubmit={submit} className="flex flex-col gap-4" noValidate>
        {publish.isError && !Object.keys(errors).length ? (
          <InlineNotice tone="bad">{errorMessage(publish.error)}</InlineNotice>
        ) : null}
        <Field label="Agent" required error={errors.agent_id}>
          {(p) => (
            <Select
              {...p}
              value={form.agent_id}
              disabled={agents.isPending}
              onChange={(e) => setForm({ ...form, agent_id: e.target.value, version: "" })}
            >
              <option value="">{agents.isPending ? "Loading agents…" : "Choose an agent"}</option>
              {candidates.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} · v{a.latest_version}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Category" error={errors.category}>
          {(p) => (
            <Select
              {...p}
              value={form.category}
              onChange={(e) => setForm({ ...form, category: e.target.value as Category })}
            >
              {(Object.keys(CATEGORY_LABEL) as Category[]).map((c) => (
                <option key={c} value={c}>
                  {CATEGORY_LABEL[c]}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Version" error={errors.version}>
          {(p) => (
            <Select
              {...p}
              value={form.version}
              disabled={!agent}
              onChange={(e) => setForm({ ...form, version: e.target.value })}
            >
              <option value="">Follow the latest approved version</option>
              {Array.from({ length: latest }, (_, i) => latest - i).map((v) => (
                <option key={v} value={v}>
                  Pin v{v}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </form>
    </Dialog>
  );
}

function LaunchDialog({ listing, onClose }: { listing: Listing; onClose: () => void }) {
  const launch = useLaunchListing();
  const [handoff, setHandoff] = useState<LaunchHandoff | null>(null);
  const start = () => launch.mutate({ listingId: listing.id }, { onSuccess: setHandoff });
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={`Launch ${listing.agent.name}`}
      description="Checks you may use the offered version, then hands you off to it."
      footer={
        handoff ? (
          <Button onClick={onClose}>Close</Button>
        ) : (
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button variant="primary" loading={launch.isPending} onClick={start}>
              Launch
            </Button>
          </>
        )
      }
    >
      {launch.isError ? (
        <InlineNotice tone="bad">{errorMessage(launch.error)}</InlineNotice>
      ) : handoff ? (
        handoff.target.mode === "hosted" ? (
          <HostedRun handoff={handoff} />
        ) : (
          <div className="flex flex-col gap-3">
            <KeyValues
              items={[
                { label: "Version", value: <span className="code">v{handoff.version}</span> },
                { label: "Protocol", value: handoff.target.protocol ?? "Not declared" },
              ]}
            />
            {handoff.target.endpoint_url ? (
              <CodeBlock label="Endpoint" copy>
                {handoff.target.endpoint_url}
              </CodeBlock>
            ) : null}
            <p className="text-xs text-muted">
              This agent runs outside Agent OS. Connect your client to its endpoint; Agent OS never
              calls it for you.
            </p>
          </div>
        )
      ) : (
        <p className="text-sm text-fg-2">
          {listing.agent.kind === "native"
            ? "Runs in Agent OS. You can try it right here."
            : "Runs outside Agent OS. You'll get its endpoint."}
        </p>
      )}
    </Dialog>
  );
}

function HostedRun({ handoff }: { handoff: LaunchHandoff }) {
  const [input, setInput] = useState('{\n  "message": "Hello"\n}');
  const [inputError, setInputError] = useState<string | null>(null);
  const [runId, setRunId] = useState<string | null>(null);
  const startRun = useStartRun();
  const run = useRun(runId);
  const canRun = useCan("runtime.run.create");
  const result = run.data;
  const go = () => {
    let parsed: unknown;
    try {
      parsed = JSON.parse(input);
    } catch {
      parsed = null;
    }
    if (!parsed || typeof parsed !== "object" || Array.isArray(parsed))
      return setInputError("Enter the input as a JSON object.");
    setInputError(null);
    startRun.mutate(
      {
        agent_id: handoff.agent_id,
        agent_version: handoff.version,
        input: parsed as Record<string, unknown>,
        mode: "playground",
      },
      { onSuccess: (r) => setRunId(r.id) },
    );
  };
  return (
    <div className="flex flex-col gap-3">
      <p className="text-sm">
        Authorized for <span className="code">v{handoff.version}</span>.
      </p>
      <Field label="Input" error={inputError}>
        {(p) => (
          <TextArea
            {...p}
            className="code min-h-20 text-[12.5px]"
            value={input}
            onChange={(e) => setInput(e.target.value)}
          />
        )}
      </Field>
      <div>
        <Button
          size="sm"
          variant="primary"
          icon={<Play aria-hidden="true" />}
          disabled={!canRun}
          loading={startRun.isPending || (result ? !isTerminal(result.status) : false)}
          onClick={go}
        >
          Run v{handoff.version}
        </Button>
      </div>
      <div aria-live="polite">
        {startRun.isError ? (
          <InlineNotice tone="bad">{errorMessage(startRun.error)}</InlineNotice>
        ) : result ? (
          <div className="flex flex-col gap-2">
            <span className="inline-flex items-center gap-2 text-xs">
              <StatusPill tone={RUN_STATUS_TONE[result.status]}>
                {RUN_STATUS_LABEL[result.status]}
              </StatusPill>
              {result.execution.simulated ? <SimulatedTag /> : null}
              <Link to={`/runs/${result.id}`} className="text-accent-text hover:underline">
                Open run
              </Link>
            </span>
            {result.error ? (
              <InlineNotice tone="bad">{result.error.message}</InlineNotice>
            ) : result.output ? (
              <CodeBlock label="Run output" copy>
                {result.output.text}
              </CodeBlock>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}
