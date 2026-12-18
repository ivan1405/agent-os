import { Link } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { StatusPill } from "@/components/ui/Badge";
import { PageHeader } from "@/components/ui/PageHeader";
import { Panel } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { formatCount, formatRelative } from "@/lib/format";
import { useChannels, type Channel } from "../api";

export const CHANNEL_STATUS: Record<
  Channel["status"],
  { label: string; tone: "ok" | "warn" | "bad" }
> = {
  connected: { label: "Connected", tone: "ok" },
  needs_setup: { label: "Needs setup", tone: "warn" },
  error: { label: "Error", tone: "bad" },
};

export function ChannelsPage() {
  const channels = useChannels();
  return (
    <PageFrame title="Channels">
      <PageHeader
        title="Channels"
        description="Where approved agents are published: Copilot, ChatGPT, Claude, MCP clients and your own endpoints."
      />
      <QueryView
        query={channels}
        moduleName="Distribution"
        loading={<LoadingState label="Loading channels" rows={4} />}
        isEmpty={(d) => d.items.length === 0}
        empty={
          <Panel>
            <EmptyState title="No channels configured" />
          </Panel>
        }
      >
        {(data) => (
          <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" aria-label="Channels">
            {data.items.map((c) => (
              <li
                key={c.id}
                className="flex min-w-0 flex-col gap-3 rounded-lg border border-line bg-surface p-4"
              >
                <div className="flex items-start gap-2">
                  <Link
                    to={`/channels/${c.id}`}
                    className="min-w-0 flex-1 font-semibold hover:underline"
                  >
                    {c.name}
                  </Link>
                  <StatusPill tone={CHANNEL_STATUS[c.status].tone}>
                    {CHANNEL_STATUS[c.status].label}
                  </StatusPill>
                </div>
                <p className="text-[13px] text-fg-2">{c.description}</p>
                {c.error ? <p className="text-[12.5px] text-bad-fg">{c.error}</p> : null}
                <p className="mt-auto border-t border-line-soft pt-3 text-xs text-muted">
                  {formatCount(c.publications)} published agents
                  {c.last_published_at ? ` · last ${formatRelative(c.last_published_at)}` : ""}
                </p>
              </li>
            ))}
          </ul>
        )}
      </QueryView>
    </PageFrame>
  );
}
