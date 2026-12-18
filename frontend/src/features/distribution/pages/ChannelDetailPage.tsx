import { CheckCircle2, Circle, Upload } from "lucide-react";
import { useState } from "react";
import { Link, useParams } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { CodeBlock } from "@/components/ui/CodeBlock";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Select } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { KeyValues, Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, InlineNotice, LoadingState } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatDate } from "@/lib/format";
import { useAgents } from "@/features/registry/api";
import { useChannel, usePublish, type ChannelDetail } from "../api";
import { CHANNEL_STATUS } from "./ChannelsPage";

const PUB_STATUS = {
  live: { label: "Live", tone: "ok" },
  pending_approval: { label: "Pending approval", tone: "warn" },
  failed: { label: "Failed", tone: "bad" },
} as const;

export function ChannelDetailPage() {
  const { channelId = "" } = useParams();
  const channel = useChannel(channelId);
  return (
    <PageFrame title={channel.data?.name ?? "Channel"} crumb={channel.data?.name}>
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
  const canPublish = useCan("distribution.publication.create");
  const [open, setOpen] = useState(false);
  const mcpUrl = c.mcp ? `${window.location.origin}${c.mcp.path}` : "";
  return (
    <>
      <PageHeader
        title={c.name}
        meta={
          <StatusPill tone={CHANNEL_STATUS[c.status].tone}>
            {CHANNEL_STATUS[c.status].label}
          </StatusPill>
        }
        description={c.description}
        actions={
          canPublish ? (
            <Button
              variant="primary"
              icon={<Upload aria-hidden="true" />}
              onClick={() => setOpen(true)}
              disabled={c.status !== "connected"}
              title={c.status !== "connected" ? "Finish setup before publishing" : undefined}
            >
              Publish agent
            </Button>
          ) : null
        }
      />
      {c.error ? <InlineNotice tone="bad">{c.error}</InlineNotice> : null}
      <div className="grid gap-4 lg:grid-cols-[minmax(0,1fr)_380px]">
        <div className="flex min-w-0 flex-col gap-4">
          {c.mcp ? (
            <Panel aria-labelledby="mcp-connection">
              <PanelHeader id="mcp-connection" title="Connect an MCP client" />
              <div className="flex flex-col gap-4 p-4">
                <KeyValues
                  items={[
                    {
                      label: "Server URL",
                      value: <span className="code text-xs break-all">{mcpUrl}</span>,
                    },
                    { label: "Transport", value: c.mcp.transport },
                    { label: "Authentication", value: c.mcp.auth },
                    {
                      label: "Tools exposed",
                      value: c.mcp.tools.length
                        ? `${c.mcp.tools.length} published agents`
                        : "None yet",
                    },
                  ]}
                />
                <CodeBlock label="MCP client configuration" copy>
                  {JSON.stringify(
                    {
                      mcpServers: {
                        "agent-os": {
                          type: "http",
                          url: mcpUrl,
                          headers: { Authorization: "Bearer <your personal access token>" },
                        },
                      },
                    },
                    null,
                    2,
                  )}
                </CodeBlock>
                {c.mcp.tools.length ? (
                  <div>
                    <h3 className="mb-1.5 text-[12.5px] font-medium">Tools</h3>
                    <ul className="flex flex-wrap gap-1.5">
                      {c.mcp.tools.map((t) => (
                        <li
                          key={t}
                          className="code rounded-sm border border-line bg-surface-2 px-1.5 py-0.5 text-xs"
                        >
                          {t}
                        </li>
                      ))}
                    </ul>
                  </div>
                ) : null}
              </div>
            </Panel>
          ) : null}
          <Panel aria-labelledby="publications">
            <PanelHeader id="publications" title="Published agents" />
            {c.publications_list.length === 0 ? (
              <EmptyState title="Nothing published here yet" compact>
                Approved agents appear here once published to {c.name}.
              </EmptyState>
            ) : (
              <Table label={`Agents published to ${c.name}`}>
                <thead>
                  <tr>
                    <TH>Agent</TH>
                    <TH>Version</TH>
                    <TH>Status</TH>
                    <TH className="hidden md:table-cell">Published</TH>
                    <TH className="hidden md:table-cell">By</TH>
                  </tr>
                </thead>
                <tbody>
                  {c.publications_list.map((p) => (
                    <TR key={p.id}>
                      <TD>
                        <Link
                          to={`/registry/${p.agent_id}`}
                          className="font-medium hover:underline"
                        >
                          {p.agent_name}
                        </Link>
                      </TD>
                      <TD className="code text-xs">{p.version}</TD>
                      <TD>
                        <StatusPill tone={PUB_STATUS[p.status].tone}>
                          {PUB_STATUS[p.status].label}
                        </StatusPill>
                      </TD>
                      <TD className="hidden md:table-cell">{formatDate(p.published_at)}</TD>
                      <TD className="hidden md:table-cell">{p.published_by}</TD>
                    </TR>
                  ))}
                </tbody>
              </Table>
            )}
          </Panel>
        </div>
        <Panel aria-labelledby="setup-guide">
          <PanelHeader id="setup-guide" title="Setup guide" />
          <ol className="flex flex-col gap-4 p-4">
            {c.setup.map((step, i) => (
              <li key={step.title} className="flex gap-3">
                {step.done ? (
                  <CheckCircle2
                    aria-hidden="true"
                    className="mt-0.5 size-[18px] shrink-0 text-ok-fg"
                  />
                ) : (
                  <Circle aria-hidden="true" className="mt-0.5 size-[18px] shrink-0 text-muted" />
                )}
                <div>
                  <p className="text-sm font-medium">
                    {i + 1}. {step.title}
                    <span className="sr-only">{step.done ? " (done)" : " (to do)"}</span>
                  </p>
                  <p className="text-[12.5px] text-fg-2">{step.body}</p>
                </div>
              </li>
            ))}
          </ol>
        </Panel>
      </div>
      {open ? <PublishDialog channel={c} onClose={() => setOpen(false)} /> : null}
    </>
  );
}

function PublishDialog({ channel, onClose }: { channel: ChannelDetail; onClose: () => void }) {
  const agents = useAgents(
    {
      q: "",
      tab: "all",
      team: "",
      status: "",
      channel: "",
      provider: "",
      sort: "name",
      cursor: null,
    },
    200,
  );
  const candidates = (agents.data?.items ?? []).filter(
    (a) => a.latest_version && (a.status === "approved" || a.status === "in_review"),
  );
  const [agentId, setAgentId] = useState("");
  const publish = usePublish(channel.id);
  const toast = useToast();
  const errors = fieldErrors(publish.error);
  const agent = candidates.find((a) => a.id === agentId);
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title={`Publish to ${channel.name}`}
      description="If this version isn't approved for this channel yet, an approval request is created instead."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            variant="primary"
            disabled={!agent?.latest_version}
            loading={publish.isPending}
            onClick={() =>
              agent?.latest_version &&
              publish.mutate(
                { agent_id: agent.id, version: agent.latest_version },
                {
                  onSuccess: (p) => {
                    toast.success(
                      p.status === "live"
                        ? `${p.agent_name} ${p.version} is live on ${channel.name}.`
                        : `Approval requested for ${p.agent_name} ${p.version} on ${channel.name}.`,
                    );
                    onClose();
                  },
                },
              )
            }
          >
            Publish
          </Button>
        </>
      }
    >
      <div className="flex flex-col gap-3">
        {publish.isError && !Object.keys(errors).length ? (
          <InlineNotice tone="bad">{errorMessage(publish.error)}</InlineNotice>
        ) : null}
        <Field
          label="Agent"
          error={errors.agent_id}
          hint={agent ? `Publishes ${agent.latest_version}, the latest version.` : undefined}
        >
          {(p) => (
            <Select
              {...p}
              value={agentId}
              onChange={(e) => setAgentId(e.target.value)}
              disabled={agents.isPending}
            >
              <option value="">{agents.isPending ? "Loading agents…" : "Choose an agent"}</option>
              {candidates.map((a) => (
                <option key={a.id} value={a.id}>
                  {a.name} · {a.latest_version}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </div>
    </Dialog>
  );
}
