import { Box, Handshake, Link2 } from "lucide-react";
import { Chip, StatusPill } from "@/components/ui/Badge";
import {
  PROTOCOL_LABEL,
  STATUS_LABEL,
  STATUS_TONE,
  type AgentProtocol,
  type AgentSource,
  type AgentStatus,
  type ChannelRef,
} from "@/features/registry/api";

export function SourceLabel({
  source,
  protocol,
}: {
  source: AgentSource;
  protocol: AgentProtocol | null;
}) {
  const Icon = source === "native" ? Box : source === "partner" ? Handshake : Link2;
  const label =
    source === "native"
      ? "Native"
      : source === "partner"
        ? "Partner"
        : `External${protocol ? ` · ${PROTOCOL_LABEL[protocol]}` : ""}`;
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-fg-2">
      <Icon aria-hidden="true" className="size-[15px] shrink-0" />
      {label}
    </span>
  );
}

export function AgentStatusPill({ status }: { status: AgentStatus }) {
  return <StatusPill tone={STATUS_TONE[status]}>{STATUS_LABEL[status]}</StatusPill>;
}

export function ChannelChips({ channels, max = 3 }: { channels: ChannelRef[]; max?: number }) {
  if (!channels.length) return <span className="text-muted">None</span>;
  const shown = channels.slice(0, max);
  return (
    <span className="flex flex-wrap gap-1">
      {shown.map((c) => (
        <Chip key={c.id}>{c.name}</Chip>
      ))}
      {channels.length > max ? <Chip>+{channels.length - max}</Chip> : null}
    </span>
  );
}

export function VersionText({ version }: { version: string | null }) {
  return <span className="code text-[12.5px] text-fg-2">{version ?? "Draft"}</span>;
}
