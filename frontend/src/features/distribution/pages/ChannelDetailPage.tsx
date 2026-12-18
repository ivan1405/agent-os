import { CheckCircle2, Circle, ExternalLink } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Link, useParams } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/Dialog";
import { Field, TextInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { KeyValues, Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, InlineNotice, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";
import { usePeopleDirectory } from "@/features/identity/api";
import { useAgentNames } from "@/features/registry/api";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatDateTime, formatRelative } from "@/lib/format";
import {
  CHANNEL_TYPE_LABEL,
  EVIDENCE_LABEL,
  SETUP_LABEL,
  SETUP_STEPS,
  SETUP_TONE,
  STATE_LABEL,
  STATE_TONE,
  useChannel,
  useChannelState,
  useRecordPublication,
  useTestChannel,
  useUpdateChannel,
  type ChannelDetail,
  type EvidenceResult,
} from "../api";
import { McpConnection } from "../components/McpConnection";

export function ChannelDetailPage() {
  const { channelId = "" } = useParams();
  const channel = useChannel(channelId);
  return (
    <PageFrame title={channel.data?.display_name ?? "Channel"} crumb={channel.data?.display_name}>
      <QueryView
        query={channel}
        moduleName="Distribution"
        loading={<LoadingState label="Loading channel" rows={6} />}
      >
        {(c) => <ChannelView channel={c} />}
      </QueryView>
    </PageFrame>
  );
}

function ChannelView({ channel: c }: { channel: ChannelDetail }) {
  const canManage = useCan("distribution.channels.manage");
  const names = useAgentNames();
  const people = usePeopleDirectory();
  const lifecycle = useChannelState(c.id);
  const toast = useToast();
  const [revoking, setRevoking] = useState(false);
  const agentName = names.data?.get(c.agent_id) ?? "Agent";
  const changeState = (action: "disable" | "enable" | "revoke") =>
    lifecycle.mutate(action, {
      onSuccess: (next) => {
        setRevoking(false);
        toast.success(`${next.display_name} is ${STATE_LABEL[next.state].toLowerCase()}.`);
      },
      onError: (e) => toast.error(errorMessage(e)),
    });

  return (
    <>
      <PageHeader
        title={c.display_name}
        meta={
          <span className="inline-flex items-center gap-2">
            <StatusPill tone={STATE_TONE[c.state]}>{STATE_LABEL[c.state]}</StatusPill>
            <StatusPill tone={SETUP_TONE[c.setup_status]}>{SETUP_LABEL[c.setup_status]}</StatusPill>
          </span>
        }
        description={
          <>
            {CHANNEL_TYPE_LABEL[c.type]} ·{" "}
            <Link to={`/registry/${c.agent_id}`} className="text-accent-text hover:underline">
              {agentName}
            </Link>{" "}
            <span className="code">v{c.agent_version}</span>
          </>
        }
        actions={
          canManage && c.state !== "revoked" ? (
            <>
              {c.state === "active" ? (
                <Button onClick={() => changeState("disable")} loading={lifecycle.isPending}>
                  Disable
                </Button>
              ) : (
                <Button onClick={() => changeState("enable")} loading={lifecycle.isPending}>
                  Enable
                </Button>
              )}
              <Button variant="danger" onClick={() => setRevoking(true)}>
                Revoke
              </Button>
            </>
          ) : null
        }
      />
      {c.state_reason ? <InlineNotice tone="warn">{c.state_reason}</InlineNotice> : null}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="flex min-w-0 flex-col gap-4">
          <SetupProgress channel={c} agentName={agentName} canManage={canManage} />
          <Panel aria-labelledby="evidence">
            <PanelHeader id="evidence" title="Evidence" subtitle="Every check is recorded" />
            {c.evidence.length === 0 ? (
              <EmptyState title="No checks recorded yet" compact>
                Run the local connection test to start.
              </EmptyState>
            ) : (
              <Table label="Channel evidence">
                <thead>
                  <tr>
                    <TH>Check</TH>
                    <TH>Result</TH>
                    <TH className="hidden md:table-cell">Setup</TH>
                    <TH>When</TH>
                    <TH className="hidden md:table-cell">By</TH>
                  </tr>
                </thead>
                <tbody>
                  {c.evidence.map((e) => (
                    <TR key={e.id}>
                      <TD>{EVIDENCE_LABEL[e.kind]}</TD>
                      <TD>
                        <StatusPill tone={e.passed ? "ok" : "bad"}>
                          {e.passed ? "Passed" : "Failed"}
                        </StatusPill>
                        {e.reason ? <p className="mt-1 text-xs text-fg-2">{e.reason}</p> : null}
                      </TD>
                      <TD className="hidden text-xs md:table-cell">
                        {SETUP_LABEL[e.status_before]} → {SETUP_LABEL[e.status_after]}
                      </TD>
                      <TD>{formatRelative(e.recorded_at)}</TD>
                      <TD className="hidden md:table-cell">{people(e.recorded_by)}</TD>
                    </TR>
                  ))}
                </tbody>
              </Table>
            )}
          </Panel>
          <McpConnection title="Connection" />
        </div>
        <div className="flex min-w-0 flex-col gap-4">
          <Panel aria-labelledby="setup-guide">
            <PanelHeader id="setup-guide" title={`Setup guide · ${c.profile.label}`} />
            <div className="flex flex-col gap-4 p-4 text-sm">
              <KeyValues
                items={[
                  { label: "Transport", value: c.profile.transport },
                  {
                    label: "Platform sign-in",
                    value: c.profile.platform_auth.join(", ") || "None",
                  },
                  {
                    label: "Local credential",
                    value: c.profile.accepts_local_credential ? "Accepted" : "Not accepted",
                  },
                ]}
              />
              {c.profile.prerequisites.length ? (
                <div>
                  <h3 className="mb-1 text-[12.5px] font-medium">Before you start</h3>
                  <ul className="list-disc pl-5 text-[12.5px] text-fg-2">
                    {c.profile.prerequisites.map((p) => (
                      <li key={p}>{p}</li>
                    ))}
                  </ul>
                </div>
              ) : null}
              <div>
                <h3 className="mb-1 text-[12.5px] font-medium">Publishing</h3>
                <p className="text-[12.5px] text-fg-2">{c.profile.publication}</p>
              </div>
              {c.profile.sources.length ? (
                <div>
                  <h3 className="mb-1 text-[12.5px] font-medium">Platform documentation</h3>
                  <ul className="flex flex-col gap-1 text-[12.5px]">
                    {c.profile.sources.map((s) => (
                      <li key={s}>
                        <a
                          href={s}
                          target="_blank"
                          rel="noreferrer noopener"
                          className="inline-flex items-center gap-1 break-all text-accent-text hover:underline"
                        >
                          {s}
                          <ExternalLink aria-hidden="true" className="size-3 shrink-0" />
                        </a>
                      </li>
                    ))}
                  </ul>
                </div>
              ) : null}
            </div>
          </Panel>
          <Panel className="p-4" aria-labelledby="channel-details">
            <h2 id="channel-details" className="mb-3 text-[14px] font-semibold">
              Details
            </h2>
            <KeyValues
              items={[
                {
                  label: "Agent",
                  value: (
                    <Link
                      to={`/registry/${c.agent_id}`}
                      className="text-accent-text hover:underline"
                    >
                      {agentName}
                    </Link>
                  ),
                },
                { label: "Version", value: <span className="code">v{c.agent_version}</span> },
                {
                  label: "Public MCP URL",
                  value: c.public_mcp_url ? (
                    <span className="code text-xs break-all">{c.public_mcp_url}</span>
                  ) : (
                    <span className="text-muted">Not set</span>
                  ),
                },
                { label: "Created", value: formatDateTime(c.created_at) },
                { label: "Updated", value: formatDateTime(c.updated_at) },
              ]}
            />
          </Panel>
        </div>
      </div>
      <ConfirmDialog
        open={revoking}
        onOpenChange={setRevoking}
        title={`Revoke ${c.display_name}?`}
        description="Revoking is permanent. Clients lose access; create a new channel to publish again."
        confirmLabel="Revoke channel"
        danger
        busy={lifecycle.isPending}
        onConfirm={() => changeState("revoke")}
      />
    </>
  );
}

function Step({
  done,
  index,
  title,
  children,
}: {
  done: boolean;
  index: number;
  title: string;
  children: ReactNode;
}) {
  return (
    <li className="flex gap-3">
      {done ? (
        <CheckCircle2 aria-hidden="true" className="mt-0.5 size-[18px] shrink-0 text-ok-fg" />
      ) : (
        <Circle aria-hidden="true" className="mt-0.5 size-[18px] shrink-0 text-muted" />
      )}
      <div className="flex min-w-0 flex-1 flex-col gap-2">
        <p className="text-sm font-medium">
          {index}. {title}
          <span className="sr-only">{done ? " (done)" : " (to do)"}</span>
        </p>
        {children}
      </div>
    </li>
  );
}

function SetupProgress({
  channel: c,
  agentName,
  canManage,
}: {
  channel: ChannelDetail;
  agentName: string;
  canManage: boolean;
}) {
  const step = SETUP_STEPS.indexOf(c.setup_status);
  const active = c.state === "active";
  const test = useTestChannel(c.id);
  const record = useRecordPublication(c.id);
  const update = useUpdateChannel(c.id);
  const toast = useToast();
  const [url, setUrl] = useState(c.public_mcp_url ?? "");
  const [reference, setReference] = useState("");
  const updateErrors = fieldErrors(update.error);
  const recordErrors = fieldErrors(record.error);
  const report = (label: string) => ({
    onSuccess: (r: EvidenceResult) =>
      r.evidence.passed
        ? toast.success(`${label} passed.`)
        : toast.error(`${label} failed: ${r.evidence.reason ?? "no reason given"}`),
    onError: (e: unknown) => toast.error(errorMessage(e)),
  });
  const can = canManage && active;

  return (
    <Panel aria-labelledby="setup-progress">
      <PanelHeader id="setup-progress" title="Setup" subtitle={SETUP_LABEL[c.setup_status]} />
      <ol className="flex flex-col gap-5 p-4">
        <Step done index={1} title="Configure">
          <p className="text-[12.5px] text-fg-2">
            Bound to {agentName} v{c.agent_version} on {CHANNEL_TYPE_LABEL[c.type]}.
          </p>
        </Step>
        <Step done={step >= 1} index={2} title="Test on this machine">
          <p className="text-[12.5px] text-fg-2">
            Calls the agent through the Agent OS MCP endpoint and records the result.
          </p>
          {can ? (
            <div>
              <Button
                size="sm"
                variant={step === 0 ? "primary" : "secondary"}
                loading={test.isPending && test.variables === "local"}
                onClick={() => test.mutate("local", report("Local connection test"))}
              >
                Run local test
              </Button>
            </div>
          ) : null}
        </Step>
        <Step done={step >= 2} index={3} title="Test from outside">
          <p className="text-[12.5px] text-fg-2">
            {CHANNEL_TYPE_LABEL[c.type]} reaches this machine through a public HTTPS URL that you
            provide.
          </p>
          {can ? (
            <div className="flex flex-wrap items-end gap-2">
              <Field
                label="Public MCP URL"
                error={updateErrors.public_mcp_url}
                className="min-w-0 flex-1"
              >
                {(p) => (
                  <TextInput
                    {...p}
                    type="url"
                    className="code"
                    placeholder="https://"
                    value={url}
                    onChange={(e) => setUrl(e.target.value)}
                  />
                )}
              </Field>
              <Button
                size="sm"
                disabled={url.trim() === (c.public_mcp_url ?? "")}
                loading={update.isPending}
                onClick={() =>
                  update.mutate(
                    { public_mcp_url: url.trim() || null },
                    { onSuccess: () => toast.success("Public MCP URL saved.") },
                  )
                }
              >
                Save URL
              </Button>
              <Button
                size="sm"
                variant={step === 1 ? "primary" : "secondary"}
                disabled={step < 1 || !c.public_mcp_url}
                title={
                  step < 1
                    ? "Pass the local test first"
                    : !c.public_mcp_url
                      ? "Save a public MCP URL first"
                      : undefined
                }
                loading={test.isPending && test.variables === "external"}
                onClick={() => test.mutate("external", report("External connection test"))}
              >
                Run external test
              </Button>
            </div>
          ) : null}
        </Step>
        <Step done={step >= 3} index={4} title="Record the publication">
          <p className="text-[12.5px] text-fg-2">{c.profile.publication}</p>
          {can ? (
            <div className="flex flex-wrap items-end gap-2">
              <Field
                label="Reference URL"
                error={recordErrors.reference_url}
                hint="Where the agent is listed on the platform."
                className="min-w-0 flex-1"
              >
                {(p) => (
                  <TextInput
                    {...p}
                    type="url"
                    className="code"
                    placeholder="https://"
                    value={reference}
                    onChange={(e) => setReference(e.target.value)}
                  />
                )}
              </Field>
              <Button
                size="sm"
                variant={step === 2 ? "primary" : "secondary"}
                disabled={step < 2 || !reference.trim()}
                title={step < 2 ? "Pass the external test first" : undefined}
                loading={record.isPending}
                onClick={() =>
                  record.mutate(reference.trim(), {
                    ...report("Publication record"),
                    onSuccess: (r) => {
                      setReference("");
                      report("Publication record").onSuccess(r);
                    },
                  })
                }
              >
                Record publication
              </Button>
            </div>
          ) : null}
        </Step>
      </ol>
    </Panel>
  );
}
