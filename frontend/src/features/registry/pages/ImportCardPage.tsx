import { AlertTriangle, ShieldCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { Chip, StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/Dialog";
import { Checkbox, Field, Select, TextArea, TextInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { KeyValues, Panel, PanelFooter, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { Segmented } from "@/components/ui/Segmented";
import { EmptyState, InlineNotice, LoadingState, PermissionDenied } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { usePeopleDirectory } from "@/features/identity/api";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatDateTime, formatRelative } from "@/lib/format";
import { useSearchState } from "@/lib/hooks/useSearchState";
import {
  VISIBILITY_LABEL,
  useAgentTeams,
  useDecideImport,
  useImport,
  useImportCard,
  useImports,
  type CardImport,
  type ImportApproval,
  type Visibility,
} from "../api";

const STATUS: Record<CardImport["status"], { label: string; tone: "warn" | "ok" | "neutral" }> = {
  pending_review: { label: "Pending review", tone: "warn" },
  registered: { label: "Registered", tone: "ok" },
  rejected: { label: "Rejected", tone: "neutral" },
};

export function ImportCardPage() {
  const canWrite = useCan("registry.imports.manage");
  return (
    <PageFrame title="Import Agent Card">
      <PageHeader
        title="Import Agent Card"
        description="Upload an A2A Agent Card, review what it declares, then approve or reject the registration."
      />
      {canWrite ? <ImportFlow /> : <PermissionDenied what="importing agents" />}
    </PageFrame>
  );
}

function ImportFlow() {
  const [s, set] = useSearchState({ import: "" });
  const selected = useImport(s.import || null);
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,420px)_minmax(0,1fr)]">
      <div className="flex min-w-0 flex-col gap-4">
        <UploadPanel onUploaded={(id) => set({ import: id })} />
        <PendingImports selected={s.import} onSelect={(id) => set({ import: id })} />
      </div>
      <Panel aria-labelledby="card-review">
        <PanelHeader
          id="card-review"
          title="2 · Review"
          subtitle="Nothing is registered until you approve"
        />
        {s.import ? (
          <QueryView
            query={selected}
            moduleName="Registry"
            loading={<LoadingState label="Loading import" rows={4} />}
          >
            {(record) => <ImportReview key={record.id} record={record} />}
          </QueryView>
        ) : (
          <p className="p-4 text-sm text-muted">
            Upload a card, or pick a pending import, to review its endpoint, skills, authentication
            and warnings.
          </p>
        )}
      </Panel>
    </div>
  );
}

function UploadPanel({ onUploaded }: { onUploaded: (id: string) => void }) {
  const [mode, setMode] = useState<"file" | "json">("file");
  const [file, setFile] = useState<File | null>(null);
  const [json, setJson] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);
  const upload = useImportCard();
  const errors = fieldErrors(upload.error);

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setLocalError(null);
    let card: File;
    if (mode === "file") {
      if (!file) return setLocalError("Choose the Agent Card JSON file.");
      card = file;
    } else {
      if (!json.trim()) return setLocalError("Paste the Agent Card JSON.");
      try {
        JSON.parse(json);
      } catch (e) {
        return setLocalError(`That isn't valid JSON: ${(e as Error).message}`);
      }
      card = new File([json], "agent-card.json", { type: "application/json" });
    }
    upload.mutate(card, { onSuccess: (record) => onUploaded(record.id) });
  };

  return (
    <Panel aria-labelledby="card-source">
      <PanelHeader id="card-source" title="1 · Agent Card" />
      <form className="flex flex-col gap-4 p-4" onSubmit={submit} noValidate>
        <Segmented
          label="Card source"
          value={mode}
          onChange={setMode}
          items={[
            { value: "file", label: "Upload file" },
            { value: "json", label: "Paste JSON" },
          ]}
        />
        {mode === "file" ? (
          <Field
            label="Agent Card file"
            error={localError ?? errors.file}
            hint="The JSON an agent serves at /.well-known/agent-card.json"
          >
            {(p) => (
              <input
                {...p}
                type="file"
                accept="application/json,.json"
                className="text-sm file:mr-3 file:rounded-md file:border file:border-line file:bg-surface-2 file:px-3 file:py-1.5 file:text-fg"
                onChange={(e) => setFile(e.target.files?.[0] ?? null)}
              />
            )}
          </Field>
        ) : (
          <Field label="Agent Card JSON" error={localError ?? errors.file}>
            {(p) => (
              <TextArea
                {...p}
                className="code min-h-56 text-xs"
                value={json}
                onChange={(e) => setJson(e.target.value)}
              />
            )}
          </Field>
        )}
        {upload.isError && !errors.file ? (
          <InlineNotice tone="bad">
            {errorMessage(upload.error)}
            {Object.entries(errors).length ? (
              <ul className="mt-1 list-disc pl-5">
                {Object.entries(errors).map(([field, issue]) => (
                  <li key={field}>
                    <span className="code">{field}</span>: {issue}
                  </li>
                ))}
              </ul>
            ) : null}
          </InlineNotice>
        ) : null}
        <Button type="submit" loading={upload.isPending}>
          Upload for review
        </Button>
      </form>
    </Panel>
  );
}

function PendingImports({
  selected,
  onSelect,
}: {
  selected: string;
  onSelect: (id: string) => void;
}) {
  const imports = useImports("pending_review");
  return (
    <Panel aria-labelledby="pending-imports">
      <PanelHeader id="pending-imports" title="Pending review" />
      <QueryView
        query={imports}
        moduleName="Registry"
        compact
        loading={<LoadingState label="Loading imports" rows={2} />}
        isEmpty={(d) => d.items.length === 0}
        empty={<EmptyState title="Nothing waiting for review" compact />}
      >
        {(data) => (
          <ul className="divide-y divide-line-soft">
            {data.items.map((i) => (
              <li key={i.id}>
                <button
                  type="button"
                  aria-current={i.id === selected || undefined}
                  onClick={() => onSelect(i.id)}
                  className="flex w-full items-center gap-3 px-4 py-2.5 text-left text-sm hover:bg-surface-2 aria-[current]:bg-surface-2"
                >
                  <span className="min-w-0 flex-1 truncate font-medium">{i.proposal.name}</span>
                  <span className="text-xs text-muted">{formatRelative(i.created_at)}</span>
                </button>
              </li>
            ))}
          </ul>
        )}
      </QueryView>
    </Panel>
  );
}

function ImportReview({ record }: { record: CardImport }) {
  const p = record.proposal;
  const people = usePeopleDirectory();
  const teams = useAgentTeams();
  const decide = useDecideImport();
  const navigate = useNavigate();
  const toast = useToast();
  const [rejecting, setRejecting] = useState(false);
  const [form, setForm] = useState({
    name: p.name,
    description: "",
    team: "",
    kind: "external" as ImportApproval["kind"],
    visibility: "tenant" as Visibility,
    publish_version: true,
  });
  const update = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));
  const errors = fieldErrors(decide.error);
  const pending = record.status === "pending_review";

  const approve = (event: FormEvent) => {
    event.preventDefault();
    decide.mutate(
      {
        id: record.id,
        approve: true,
        body: {
          kind: form.kind,
          visibility: form.visibility,
          publish_version: form.publish_version,
          name: form.name.trim() || undefined,
          description: form.description.trim() || undefined,
          team: form.team.trim() || null,
        },
      },
      {
        onSuccess: (result) => {
          if (!("agent" in result)) return;
          toast.success(`${result.agent.name} registered from its Agent Card.`);
          navigate(`/registry/${result.agent.id}`);
        },
      },
    );
  };

  const reject = () =>
    decide.mutate(
      { id: record.id, approve: false },
      {
        onSuccess: () => {
          setRejecting(false);
          toast.success("Import rejected; nothing was registered.");
        },
      },
    );

  return (
    <form onSubmit={approve} noValidate>
      <div className="flex flex-col gap-4 p-4">
        <div className="flex flex-wrap items-center gap-2">
          <h3 className="min-w-0 flex-1 text-lg font-semibold">{p.name}</h3>
          <StatusPill tone={STATUS[record.status].tone}>{STATUS[record.status].label}</StatusPill>
        </div>
        {record.warnings.length ? (
          <InlineNotice tone="warn">
            <ul className="flex flex-col gap-1">
              {record.warnings.map((w) => (
                <li key={`${w.field}-${w.issue}`} className="flex gap-2">
                  <AlertTriangle aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
                  <span>
                    <span className="code">{w.field}</span>: {w.issue}
                  </span>
                </li>
              ))}
            </ul>
          </InlineNotice>
        ) : (
          <InlineNotice tone="ok">
            <span className="inline-flex items-center gap-2">
              <ShieldCheck aria-hidden="true" className="size-4" /> No problems found.
            </span>
          </InlineNotice>
        )}
        <div>
          <p className="text-xs font-semibold text-muted uppercase">
            Card description (unverified)
          </p>
          <p className="text-sm text-fg-2">{p.description || "None"}</p>
        </div>
        <KeyValues
          items={[
            {
              label: "Endpoint",
              value: <span className="code text-xs break-all">{p.endpoint?.url ?? "—"}</span>,
            },
            {
              label: "Card version",
              value: <span className="code">{p.external_version || "—"}</span>,
            },
            {
              label: "Provider",
              value: p.provider ?? <span className="text-muted">Not declared</span>,
            },
            {
              label: "A2A protocol",
              value: <span className="code">{p.endpoint?.protocol_version ?? "—"}</span>,
            },
            {
              label: "Authentication",
              value: p.security_schemes?.length ? (
                p.security_schemes.join(", ")
              ) : (
                <StatusPill tone="warn">None declared</StatusPill>
              ),
            },
            { label: "Streaming", value: p.streaming ? "Yes" : "No" },
            {
              label: "Card digest",
              value: <span className="code text-xs break-all">{record.card_digest}</span>,
            },
            {
              label: "Uploaded",
              value: `${people(record.created_by)} · ${formatDateTime(record.created_at)}`,
            },
          ]}
        />
        <div>
          <h4 className="mb-2 text-sm font-semibold">Skills ({p.skills.length})</h4>
          {p.skills.length ? (
            <ul className="flex flex-col divide-y divide-line-soft rounded-md border border-line">
              {p.skills.map((s) => (
                <li key={s.id} className="px-3 py-2 text-sm">
                  <p className="font-medium">{s.name}</p>
                  <p className="text-xs text-fg-2">{s.description}</p>
                  {s.tags.length ? (
                    <div className="mt-1 flex flex-wrap gap-1">
                      {s.tags.map((t) => (
                        <Chip key={t}>{t}</Chip>
                      ))}
                    </div>
                  ) : null}
                </li>
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted">The card declares no skills.</p>
          )}
        </div>
        {pending ? (
          <div className="grid gap-4 border-t border-line-soft pt-4 md:grid-cols-2">
            {decide.isError && !Object.keys(errors).length ? (
              <div className="md:col-span-2">
                <InlineNotice tone="bad">{errorMessage(decide.error)}</InlineNotice>
              </div>
            ) : null}
            <Field label="Name" error={errors.name}>
              {(f) => (
                <TextInput
                  {...f}
                  value={form.name}
                  onChange={(e) => update({ name: e.target.value })}
                />
              )}
            </Field>
            <Field label="Source" error={errors.kind}>
              {(f) => (
                <Select
                  {...f}
                  value={form.kind}
                  onChange={(e) => update({ kind: e.target.value as ImportApproval["kind"] })}
                >
                  <option value="external">External</option>
                  <option value="partner">Partner</option>
                </Select>
              )}
            </Field>
            <Field label="Owning team" error={errors.team}>
              {(f) => (
                <>
                  <TextInput
                    {...f}
                    list="import-teams"
                    value={form.team}
                    onChange={(e) => update({ team: e.target.value })}
                  />
                  <datalist id="import-teams">
                    {teams.map((t) => (
                      <option key={t} value={t} />
                    ))}
                  </datalist>
                </>
              )}
            </Field>
            <Field label="Visibility" error={errors.visibility}>
              {(f) => (
                <Select
                  {...f}
                  value={form.visibility}
                  onChange={(e) => update({ visibility: e.target.value as Visibility })}
                >
                  {(Object.keys(VISIBILITY_LABEL) as Visibility[]).map((v) => (
                    <option key={v} value={v}>
                      {VISIBILITY_LABEL[v]}
                    </option>
                  ))}
                </Select>
              )}
            </Field>
            <Field
              label="Description"
              className="md:col-span-2"
              error={errors.description}
              hint="Your own words replace the card's unverified description."
            >
              {(f) => (
                <TextArea
                  {...f}
                  className="min-h-16"
                  value={form.description}
                  onChange={(e) => update({ description: e.target.value })}
                />
              )}
            </Field>
            <div className="flex items-center gap-2 text-sm md:col-span-2">
              <Checkbox
                id="import-publish-version"
                checked={form.publish_version}
                onChange={(e) => update({ publish_version: e.target.checked })}
              />
              <label htmlFor="import-publish-version">Publish version 1 from this card</label>
            </div>
          </div>
        ) : record.status === "registered" && record.agent_id ? (
          <InlineNotice tone="ok">
            Registered by {people(record.decided_by)}.{" "}
            <Link to={`/registry/${record.agent_id}`} className="font-medium underline">
              Open the agent
            </Link>
          </InlineNotice>
        ) : (
          <InlineNotice tone="neutral">
            Rejected by {people(record.decided_by)}
            {record.decided_at ? ` on ${formatDateTime(record.decided_at)}` : ""}.
          </InlineNotice>
        )}
      </div>
      {pending ? (
        <PanelFooter className="justify-end">
          <span className="mr-auto">
            Approving registers the agent; it never calls the endpoint.
          </span>
          <Button type="button" variant="danger" onClick={() => setRejecting(true)}>
            Reject
          </Button>
          <Button type="submit" variant="primary" loading={decide.isPending && !rejecting}>
            Approve and register
          </Button>
        </PanelFooter>
      ) : null}
      <ConfirmDialog
        open={rejecting}
        onOpenChange={setRejecting}
        title="Reject this import?"
        description="Nothing is registered. Upload the card again to start over."
        confirmLabel="Reject import"
        danger
        busy={decide.isPending}
        onConfirm={reject}
      />
    </form>
  );
}
