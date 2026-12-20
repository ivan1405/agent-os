import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Link, useNavigate } from "react-router";
import { ProviderIcon } from "@/components/domain/ProviderIcon";
import { Button } from "@/components/ui/Button";
import { Panel, PanelHeader } from "@/components/ui/Panel";
import { InlineNotice, LoadingState } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import {
  SOURCE_KIND_LABEL,
  useCloudConnections,
  type CloudAgent,
  type RemoteKind,
} from "@/features/ingestion/api";
import { api } from "@/lib/api/client";
import { errorMessage } from "@/lib/api/errors";
import { useTenantKey } from "@/lib/api/queryKeys";
import { useCan, useModuleState } from "@/lib/capabilities/CapabilitiesProvider";
import { formatRelative } from "@/lib/format";
import { providerForSource } from "@/lib/providers";
import type { Agent } from "../api";

export function CloudAgents() {
  const available = useModuleState("ingestion") === "available";
  const canRead = useCan("ingestion.sources.read");
  const canRegister = useCan("registry.agents.register");
  const canPublish = useCan("registry.versions.publish");
  const connections = useCloudConnections(available && canRead);
  if (!available || !canRead) return null;
  const items = connections.data?.pages.flatMap((page) => page.items) ?? [];
  const agents = new Map<string, { agent: CloudAgent; provider: RemoteKind }>();
  for (const { agents: inventory, kind } of items)
    for (const agent of inventory)
      agents.set(JSON.stringify([kind, agent.external_id]), { agent, provider: kind });

  return (
    <Panel aria-labelledby="cloud-agents">
      <PanelHeader
        id="cloud-agents"
        title="Cloud agents"
        subtitle="Agents synced from your connected cloud providers. Register to share metadata in the marketplace; the agent still runs on its provider."
        actions={
          <Link to="/ingestion" className="text-sm underline">
            Manage connections
          </Link>
        }
      />
      <div className="space-y-3 px-5 py-4">
        {connections.isPending ? <LoadingState label="Loading cloud agents" rows={1} /> : null}
        {connections.isError ? (
          <InlineNotice tone="bad">{errorMessage(connections.error)}</InlineNotice>
        ) : null}
        {connections.isSuccess && !agents.size ? (
          <p className="text-sm text-muted">
            {items.length
              ? "No cloud agents synced yet. Check your connection status in Ingestion."
              : "Connect a provider in Ingestion to sync your cloud agents."}
          </p>
        ) : null}
        {[...agents].map(([id, item]) => (
          <CloudAgentRow key={id} {...item} canRegister={canRegister && canPublish} />
        ))}
        {connections.hasNextPage ? (
          <Button
            loading={connections.isFetchingNextPage}
            onClick={() => void connections.fetchNextPage()}
          >
            Load more connections
          </Button>
        ) : null}
      </div>
    </Panel>
  );
}

function CloudAgentRow({
  agent,
  provider,
  canRegister,
}: {
  agent: CloudAgent;
  provider: RemoteKind;
  canRegister: boolean;
}) {
  const key = useTenantKey();
  const cache = useQueryClient();
  const navigate = useNavigate();
  const toast = useToast();
  const register = useMutation({
    mutationFn: () =>
      api<Agent>("/api/v1/registry/agents/cloud", {
        method: "POST",
        body: { ...agent, provider },
      }),
    onSuccess: (registered) => {
      void cache.invalidateQueries({ queryKey: key("registry") });
      void navigate(`/registry/${registered.id}`);
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  return (
    <div className="flex flex-wrap items-start justify-between gap-3 rounded-md border border-line p-3">
      <div className="min-w-0 space-y-1 break-words text-sm">
        <p className="flex items-center gap-2 font-semibold">
          <ProviderIcon provider={providerForSource(provider)} className="shrink-0" />
          {agent.name}
        </p>
        <p className="text-muted">
          {SOURCE_KIND_LABEL[provider]}
          {agent.model ? ` · ${agent.model}` : ""}
          {agent.updated_at ? ` · Updated ${formatRelative(agent.updated_at)}` : ""}
        </p>
        {agent.description ? <p>{agent.description}</p> : null}
      </div>
      {canRegister ? (
        <Button
          size="sm"
          variant="primary"
          loading={register.isPending}
          aria-label={`Register or open ${agent.name}`}
          onClick={() => register.mutate()}
        >
          Register or open
        </Button>
      ) : null}
    </div>
  );
}
