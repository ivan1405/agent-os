import { KeyRound, Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { CodeBlock } from "@/components/ui/CodeBlock";
import { ConfirmDialog, Dialog } from "@/components/ui/Dialog";
import { Field, FilterSelect, Select, TextInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, InlineNotice, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";
import { useAgentDirectory, useAgentNames, useAgentVersions } from "@/features/registry/api";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatDate, formatRelative } from "@/lib/format";
import { useSearchState } from "@/lib/hooks/useSearchState";
import {
  CHANNEL_TYPE_LABEL,
  SETUP_LABEL,
  SETUP_TONE,
  STATE_LABEL,
  STATE_TONE,
  useChannels,
  useChannelTypes,
  useCreateChannel,
  useCredentials,
  useIssueCredential,
  useRevokeCredential,
  type Channel,
  type ChannelType,
  type Credential,
  type IssuedCredential,
} from "../api";
import { McpConnection } from "../components/McpConnection";

export function ChannelsPage() {
  const [s, set] = useSearchState({ type: "" });
  const channels = useChannels();
  const names = useAgentNames();
  const canManage = useCan("distribution.channels.manage");
  const canCredentials = useCan("distribution.credentials.manage");
  const [open, setOpen] = useState(false);
  const name = (id: string) => names.data?.get(id) ?? `Agent ${id.slice(0, 8)}`;
  return (
    <PageFrame title="Channels">
      <PageHeader
        title="Channels"
        description="Where approved agent versions are published: ChatGPT, Claude, Microsoft 365 Copilot and MCP clients."
        actions={
          canManage ? (
            <Button
              variant="primary"
              icon={<Plus aria-hidden="true" />}
              onClick={() => setOpen(true)}
            >
              New channel
            </Button>
          ) : null
        }
      />
      <div role="search" aria-label="Filter channels" className="flex flex-wrap items-center gap-2">
        <FilterSelect
          label="Platform"
          value={s.type}
          onChange={(type) => set({ type })}
          options={(Object.keys(CHANNEL_TYPE_LABEL) as ChannelType[]).map((v) => ({
            value: v,
            label: CHANNEL_TYPE_LABEL[v],
          }))}
        />
      </div>
      <div className="grid gap-4 xl:grid-cols-[minmax(0,1fr)_400px]">
        <QueryView
          query={channels}
          moduleName="Distribution"
          loading={
            <Panel>
              <LoadingState label="Loading channels" rows={4} />
            </Panel>
          }
          isEmpty={(d) => d.items.filter((c) => !s.type || c.type === s.type).length === 0}
          empty={
            <Panel>
              <EmptyState
                title={s.type ? "No channels on this platform" : "No channels yet"}
                action={
                  canManage ? (
                    <Button variant="primary" onClick={() => setOpen(true)}>
                      New channel
                    </Button>
                  ) : null
                }
              >
                A channel binds one exact agent version to ChatGPT, Claude, Copilot or an MCP
                client, with a setup guide for each.
              </EmptyState>
            </Panel>
          }
        >
          {(data) => (
            <ul className="grid content-start gap-3 sm:grid-cols-2" aria-label="Channels">
              {data.items
                .filter((c) => !s.type || c.type === s.type)
                .map((c) => (
                  <ChannelCard key={c.id} channel={c} agentName={name(c.agent_id)} />
                ))}
            </ul>
          )}
        </QueryView>
        <div className="flex min-w-0 flex-col gap-4">
          <McpConnection />
          {canCredentials ? <Credentials channels={channels.data?.items ?? []} /> : null}
        </div>
      </div>
      {open ? <NewChannelDialog onClose={() => setOpen(false)} /> : null}
    </PageFrame>
  );
}

function ChannelCard({ channel: c, agentName }: { channel: Channel; agentName: string }) {
  return (
    <li className="flex min-w-0 flex-col gap-3 rounded-lg border border-line bg-surface p-4">
      <div className="flex items-start gap-2">
        <Link to={`/channels/${c.id}`} className="min-w-0 flex-1 font-semibold hover:underline">
          {c.display_name}
        </Link>
        <StatusPill tone={STATE_TONE[c.state]}>{STATE_LABEL[c.state]}</StatusPill>
      </div>
      <p className="text-[13px] text-fg-2">
        {CHANNEL_TYPE_LABEL[c.type]} · {agentName}{" "}
        <span className="code text-xs">v{c.agent_version}</span>
      </p>
      <div>
        <StatusPill tone={SETUP_TONE[c.setup_status]}>{SETUP_LABEL[c.setup_status]}</StatusPill>
      </div>
      {c.state_reason ? <p className="text-[12.5px] text-warn-fg">{c.state_reason}</p> : null}
      <p className="mt-auto border-t border-line-soft pt-3 text-xs text-muted">
        Updated {formatRelative(c.updated_at)}
      </p>
    </li>
  );
}

function NewChannelDialog({ onClose }: { onClose: () => void }) {
  const types = useChannelTypes();
  const directory = useAgentDirectory();
  const agents = [...directory.values()]
    .filter((a) => a.latest_version !== null && a.lifecycle !== "retired")
    .sort((a, b) => a.name.localeCompare(b.name));
  const [form, setForm] = useState({
    type: "mcp" as ChannelType,
    agent_id: "",
    agent_version: "",
    display_name: "",
    public_mcp_url: "",
  });
  const versions = useAgentVersions(form.agent_id || null, !!form.agent_id);
  const published = (versions.data?.items ?? []).filter((v) => v.withdrawn_at === null);
  const agent = directory.get(form.agent_id);
  const profile = types.data?.find((t) => t.type === form.type);
  const create = useCreateChannel();
  const navigate = useNavigate();
  const toast = useToast();
  const errors = fieldErrors(create.error);
  const fallbackName = agent ? `${agent.name} on ${CHANNEL_TYPE_LABEL[form.type]}` : "";

  const submit = (event: FormEvent) => {
    event.preventDefault();
    if (!form.agent_id || !form.agent_version) return;
    create.mutate(
      {
        type: form.type,
        agent_id: form.agent_id,
        agent_version: Number(form.agent_version),
        display_name: form.display_name.trim() || fallbackName,
        public_mcp_url: form.public_mcp_url.trim() || null,
      },
      {
        onSuccess: (c) => {
          toast.success(`${c.display_name} created. Follow the setup guide to verify it.`);
          onClose();
          navigate(`/channels/${c.id}`);
        },
      },
    );
  };

  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title="New channel"
      description="Binds one exact published version. Publishing a newer version needs a new channel."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            type="submit"
            form="new-channel"
            disabled={!form.agent_id || !form.agent_version}
            loading={create.isPending}
          >
            Create channel
          </Button>
        </>
      }
    >
      <form id="new-channel" onSubmit={submit} className="flex flex-col gap-4" noValidate>
        {create.isError && !Object.keys(errors).length ? (
          <InlineNotice tone="bad">{errorMessage(create.error)}</InlineNotice>
        ) : null}
        <Field
          label="Platform"
          error={errors.type}
          hint={profile ? `${profile.label} · ${profile.transport}` : undefined}
        >
          {(p) => (
            <Select
              {...p}
              value={form.type}
              onChange={(e) => setForm({ ...form, type: e.target.value as ChannelType })}
            >
              {(
                types.data?.map((t) => t.type) ?? (Object.keys(CHANNEL_TYPE_LABEL) as ChannelType[])
              ).map((t) => (
                <option key={t} value={t}>
                  {CHANNEL_TYPE_LABEL[t]}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Agent" required error={errors.agent_id}>
          {(p) => (
            <Select
              {...p}
              value={form.agent_id}
              onChange={(e) => {
                const next = directory.get(e.target.value);
                setForm({
                  ...form,
                  agent_id: e.target.value,
                  agent_version: next?.latest_version ? String(next.latest_version) : "",
                });
              }}
            >
              <option value="">Choose an agent with a published version</option>
              {agents.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Version" required error={errors.agent_version}>
          {(p) => (
            <Select
              {...p}
              value={form.agent_version}
              disabled={!form.agent_id}
              onChange={(e) => setForm({ ...form, agent_version: e.target.value })}
            >
              {(published.length
                ? published.map((v) => v.version)
                : agent?.latest_version
                  ? [agent.latest_version]
                  : []
              ).map((v) => (
                <option key={v} value={v}>
                  v{v}
                  {v === agent?.latest_version ? " · latest" : ""}
                </option>
              ))}
            </Select>
          )}
        </Field>
        <Field label="Display name" error={errors.display_name}>
          {(p) => (
            <TextInput
              {...p}
              placeholder={fallbackName}
              value={form.display_name}
              onChange={(e) => setForm({ ...form, display_name: e.target.value })}
            />
          )}
        </Field>
        <Field
          label="Public MCP URL"
          error={errors.public_mcp_url}
          hint="Optional. The HTTPS address external platforms use to reach this machine."
        >
          {(p) => (
            <TextInput
              {...p}
              type="url"
              className="code"
              placeholder="https://"
              value={form.public_mcp_url}
              onChange={(e) => setForm({ ...form, public_mcp_url: e.target.value })}
            />
          )}
        </Field>
      </form>
    </Dialog>
  );
}

const CREDENTIAL_TONE = { active: "ok", revoked: "neutral", expired: "warn" } as const;

function Credentials({ channels }: { channels: Channel[] }) {
  const credentials = useCredentials();
  const revoke = useRevokeCredential();
  const toast = useToast();
  const [issuing, setIssuing] = useState(false);
  const [revoking, setRevoking] = useState<Credential | null>(null);
  const channelName = (id: string | null) =>
    id ? (channels.find((c) => c.id === id)?.display_name ?? "Channel") : "Any channel";
  return (
    <Panel aria-labelledby="credentials">
      <PanelHeader
        id="credentials"
        title="MCP credentials"
        actions={
          <Button size="sm" icon={<KeyRound aria-hidden="true" />} onClick={() => setIssuing(true)}>
            Issue credential
          </Button>
        }
      />
      <QueryView
        query={credentials}
        moduleName="Distribution"
        compact
        loading={<LoadingState rows={2} />}
        isEmpty={(d) => d.items.length === 0}
        empty={<EmptyState title="No credentials yet" compact />}
      >
        {(data) => (
          <Table label="MCP credentials">
            <thead>
              <tr>
                <TH>Name</TH>
                <TH>Status</TH>
                <TH className="hidden sm:table-cell">Expires</TH>
                <TH>
                  <span className="sr-only">Actions</span>
                </TH>
              </tr>
            </thead>
            <tbody>
              {data.items.map((c) => (
                <TR key={c.id}>
                  <TD>
                    <span className="font-medium">{c.name}</span>
                    <span className="block text-xs text-muted">
                      <span className="code">{c.display_prefix}…</span> ·{" "}
                      {channelName(c.channel_id)}
                    </span>
                  </TD>
                  <TD>
                    <StatusPill tone={CREDENTIAL_TONE[c.status]}>{c.status}</StatusPill>
                  </TD>
                  <TD className="hidden sm:table-cell">{formatDate(c.expires_at)}</TD>
                  <TD align="right">
                    {c.status === "active" ? (
                      <Button size="sm" variant="ghost" onClick={() => setRevoking(c)}>
                        Revoke
                      </Button>
                    ) : null}
                  </TD>
                </TR>
              ))}
            </tbody>
          </Table>
        )}
      </QueryView>
      {issuing ? (
        <IssueCredentialDialog channels={channels} onClose={() => setIssuing(false)} />
      ) : null}
      <ConfirmDialog
        open={!!revoking}
        onOpenChange={(open) => !open && setRevoking(null)}
        title={`Revoke ${revoking?.name ?? "credential"}?`}
        description="Clients using it stop working immediately."
        confirmLabel="Revoke credential"
        danger
        busy={revoke.isPending}
        onConfirm={() =>
          revoking &&
          revoke.mutate(revoking.id, {
            onSuccess: () => {
              toast.success("Credential revoked.");
              setRevoking(null);
            },
            onError: (e) => toast.error(errorMessage(e)),
          })
        }
      />
    </Panel>
  );
}

function IssueCredentialDialog({
  channels,
  onClose,
}: {
  channels: Channel[];
  onClose: () => void;
}) {
  const [form, setForm] = useState({ name: "", channel_id: "", ttl_days: "30" });
  const [issued, setIssued] = useState<IssuedCredential | null>(null);
  const issue = useIssueCredential();
  const errors = fieldErrors(issue.error);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    issue.mutate(
      {
        name: form.name.trim(),
        channel_id: form.channel_id || null,
        ttl_days: form.ttl_days ? Number(form.ttl_days) : null,
      },
      { onSuccess: setIssued },
    );
  };
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={issued ? "Copy your credential" : "Issue MCP credential"}
      description={
        issued
          ? "This is the only time the full credential is shown."
          : "For MCP clients on this machine. It's shown once."
      }
      footer={
        issued ? (
          <Button variant="primary" onClick={onClose}>
            Done
          </Button>
        ) : (
          <>
            <Button onClick={onClose}>Cancel</Button>
            <Button
              variant="primary"
              type="submit"
              form="issue-credential"
              loading={issue.isPending}
            >
              Issue credential
            </Button>
          </>
        )
      }
    >
      {issued ? (
        <CodeBlock label="Credential" copy>
          {issued.token}
        </CodeBlock>
      ) : (
        <form id="issue-credential" onSubmit={submit} className="flex flex-col gap-4" noValidate>
          {issue.isError && !Object.keys(errors).length ? (
            <InlineNotice tone="bad">{errorMessage(issue.error)}</InlineNotice>
          ) : null}
          <Field
            label="Name"
            required
            error={errors.name}
            hint="For example: Claude Desktop on my laptop"
          >
            {(p) => (
              <TextInput
                {...p}
                value={form.name}
                onChange={(e) => setForm({ ...form, name: e.target.value })}
              />
            )}
          </Field>
          <Field label="Limit to channel" error={errors.channel_id}>
            {(p) => (
              <Select
                {...p}
                value={form.channel_id}
                onChange={(e) => setForm({ ...form, channel_id: e.target.value })}
              >
                <option value="">Any channel</option>
                {channels
                  .filter((c) => c.state === "active")
                  .map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.display_name}
                    </option>
                  ))}
              </Select>
            )}
          </Field>
          <Field label="Expires after (days)" error={errors.ttl_days}>
            {(p) => (
              <TextInput
                {...p}
                type="number"
                min={1}
                inputMode="numeric"
                value={form.ttl_days}
                onChange={(e) => setForm({ ...form, ttl_days: e.target.value })}
              />
            )}
          </Field>
        </form>
      )}
    </Dialog>
  );
}
