import { Box, Handshake, Link2 } from "lucide-react";
import { StatusPill } from "@/components/ui/Badge";
import {
  KIND_LABEL,
  LIFECYCLE_LABEL,
  LIFECYCLE_TONE,
  PROTOCOL_LABEL,
  type AgentKind,
  type AgentLifecycle,
  type AgentProtocol,
} from "@/features/registry/api";

export function SourceLabel({
  kind,
  protocol,
}: {
  kind: AgentKind;
  protocol: AgentProtocol | null;
}) {
  const Icon = kind === "native" ? Box : kind === "partner" ? Handshake : Link2;
  return (
    <span className="inline-flex items-center gap-1.5 whitespace-nowrap text-fg-2">
      <Icon aria-hidden="true" className="size-[15px] shrink-0" />
      {KIND_LABEL[kind]}
      {kind !== "native" && protocol ? ` · ${PROTOCOL_LABEL[protocol]}` : ""}
    </span>
  );
}

export function AgentStatusPill({ lifecycle }: { lifecycle: AgentLifecycle }) {
  return <StatusPill tone={LIFECYCLE_TONE[lifecycle]}>{LIFECYCLE_LABEL[lifecycle]}</StatusPill>;
}

/** Published versions are whole numbers; null means nothing is published yet. */
export function VersionText({
  version,
  draft = "Not published",
}: {
  version: number | null;
  draft?: string;
}) {
  return (
    <span className="code text-[12.5px] text-fg-2">{version === null ? draft : `v${version}`}</span>
  );
}
