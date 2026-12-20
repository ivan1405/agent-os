import { useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { ProviderIcon } from "@/components/domain/ProviderIcon";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog, Dialog } from "@/components/ui/Dialog";
import { Field, Select, TextInput } from "@/components/ui/Form";
import { Panel, PanelHeader } from "@/components/ui/Panel";
import { InlineNotice, LoadingState } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { api } from "@/lib/api/client";
import { errorMessage } from "@/lib/api/errors";
import { useTenantKey } from "@/lib/api/queryKeys";
import { providerForSource } from "@/lib/providers";
import {
  CONNECTIONS_PATH as PATH,
  SOURCE_KIND_LABEL,
  useCloudConnections,
  type Connection,
  type ConnectionCreate,
  type RemoteKind,
} from "../api";

const FAILURE_MESSAGE: Record<NonNullable<Connection["failure"]>, string> = {
  invalid_credentials: "The credential was rejected. Check its permissions, then reconnect.",
  invalid_report: "The provider returned an unsupported or oversized agent inventory.",
  not_licensed: "Ingestion is not licensed for this organization.",
  provider_unavailable: "The provider inventory is unavailable. Sync will retry automatically.",
};

const CREDENTIAL_HINT: Record<RemoteKind, string> = {
  github_copilot:
    "Use a GitHub token with Contents read access, and Enterprise AI controls read access for enterprise discovery.",
  openai:
    "Use a project API key for the OpenAI Agents API. Personal ChatGPT GPTs and Workspace Agents are not included.",
  anthropic:
    "Use a Claude workspace API key with Managed Agents access. Claude.ai projects are not included.",
  copilot_studio: "Use the client secret of a Dataverse application user with Agent read access.",
};

export function AccountConnections({ canManage }: { canManage: boolean }) {
  const key = useTenantKey();
  const cache = useQueryClient();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<Connection | null>(null);
  const connections = useCloudConnections();
  const remove = useMutation({
    mutationFn: (id: string) =>
      api<undefined>(`${PATH}/${encodeURIComponent(id)}`, { method: "DELETE" }),
    onSuccess: () => {
      setRemoving(null);
      toast.success("Connection removed.");
      return cache.invalidateQueries({ queryKey: key("ingestion") });
    },
    onError: (error) => toast.error(errorMessage(error)),
  });
  const items = connections.data?.pages.flatMap((page) => page.items) ?? [];
  return (
    <Panel aria-labelledby="account-connections">
      <PanelHeader
        id="account-connections"
        title="Connect account"
        subtitle="Sync reusable agents into Registry → My agents. Only you can browse your connection’s inventory."
        actions={canManage ? <Button onClick={() => setAdding(true)}>Add connection</Button> : null}
      />
      <div className="space-y-3 px-5 py-4">
        {connections.isPending ? <LoadingState label="Loading connections" rows={1} /> : null}
        {connections.isError ? (
          <InlineNotice tone="bad">{errorMessage(connections.error)}</InlineNotice>
        ) : null}
        {connections.isSuccess && !items.length ? (
          <p className="text-sm text-muted">No remote accounts connected.</p>
        ) : null}
        {items.map((item) => (
          <ConnectionRow
            key={item.id}
            item={item}
            remove={canManage ? () => setRemoving(item) : undefined}
          />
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
      {adding ? <ConnectDialog onClose={() => setAdding(false)} /> : null}
      {removing ? (
        <ConfirmDialog
          open
          onOpenChange={(open) => {
            if (!open) setRemoving(null);
          }}
          title="Remove connection"
          description={`Remove ${removing.name} and its stored inventory and credential? Registered agents remain in the registry.`}
          confirmLabel="Remove"
          danger
          busy={remove.isPending}
          onConfirm={() => remove.mutate(removing.id)}
        />
      ) : null}
    </Panel>
  );
}

function ConnectionRow({ item, remove }: { item: Connection; remove?: () => void }) {
  return (
    <div className="flex flex-wrap items-start justify-between gap-3 rounded-md border border-line p-3">
      <div className="space-y-1 text-sm">
        <p className="flex items-center gap-2 font-semibold">
          <ProviderIcon provider={providerForSource(item.kind)} decorative />
          {item.name}
        </p>
        <p className="text-muted">
          {SOURCE_KIND_LABEL[item.kind]}
          {item.organization ? ` · ${item.organization}` : ""}
        </p>
        <p className="text-muted">
          {item.failure
            ? FAILURE_MESSAGE[item.failure]
            : item.last_sync_at
              ? `Synced · ${item.agents.length} ${item.agents.length === 1 ? "agent" : "agents"}`
              : "Waiting for first sync"}
        </p>
      </div>
      <div className="flex items-center gap-3">
        {remove ? (
          <Button size="sm" onClick={remove} aria-label={`Remove ${item.name}`}>
            Remove
          </Button>
        ) : null}
      </div>
    </div>
  );
}

function ConnectDialog({ onClose }: { onClose: () => void }) {
  const [kind, setKind] = useState<RemoteKind>("github_copilot");
  const [name, setName] = useState("");
  const [organization, setOrganization] = useState("");
  const [environment, setEnvironment] = useState("");
  const [tenant, setTenant] = useState("");
  const [application, setApplication] = useState("");
  const [token, setToken] = useState("");
  const key = useTenantKey();
  const cache = useQueryClient();
  const toast = useToast();
  const create = useMutation({
    gcTime: 0,
    mutationFn: (body: ConnectionCreate) => api<Connection>(PATH, { method: "POST", body }),
    onSuccess: () => {
      toast.success("Connection added. The first sync will start automatically.");
      onClose();
      return cache.invalidateQueries({ queryKey: key("ingestion") });
    },
  });
  const isGitHub = kind === "github_copilot";
  const isStudio = kind === "copilot_studio";
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    create.mutate({
      kind,
      name: name.trim(),
      organization: isGitHub ? organization.trim() : null,
      ...(isStudio
        ? {
            environment_url: environment.trim(),
            tenant_id: tenant.trim(),
            client_id: application.trim(),
          }
        : {}),
      token,
    });
    setToken("");
  }
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title="Connect a provider account"
      description="The credential is encrypted and is not shown after saving."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button
            form="account-connection-form"
            type="submit"
            variant="primary"
            loading={create.isPending}
            disabled={!token || !name.trim()}
          >
            Connect
          </Button>
        </>
      }
    >
      <form id="account-connection-form" className="space-y-4" onSubmit={submit}>
        {create.isError ? (
          <InlineNotice tone="bad">{errorMessage(create.error)}</InlineNotice>
        ) : null}
        <Field label="Provider">
          {(props) => (
            <Select
              {...props}
              value={kind}
              onChange={(event) => setKind(event.target.value as RemoteKind)}
            >
              <option value="github_copilot">GitHub Copilot</option>
              <option value="openai">OpenAI API</option>
              <option value="anthropic">Anthropic Managed Agents</option>
              <option value="copilot_studio">Microsoft Copilot Studio</option>
            </Select>
          )}
        </Field>
        <Field label="Connection name" required>
          {(props) => (
            <TextInput
              {...props}
              required
              maxLength={80}
              value={name}
              onChange={(event) => setName(event.target.value)}
            />
          )}
        </Field>
        {isGitHub ? (
          <Field
            label="GitHub scope"
            hint="Organization, owner/repository, or enterprise:<slug>"
            required
          >
            {(props) => (
              <TextInput
                {...props}
                required
                maxLength={140}
                value={organization}
                onChange={(event) => setOrganization(event.target.value)}
              />
            )}
          </Field>
        ) : null}
        {isStudio ? (
          <>
            <Field label="Dataverse environment URL" required>
              {(props) => (
                <TextInput
                  {...props}
                  type="url"
                  required
                  value={environment}
                  onChange={(e) => setEnvironment(e.target.value)}
                />
              )}
            </Field>
            <Field label="Entra tenant ID" required>
              {(props) => (
                <TextInput
                  {...props}
                  required
                  value={tenant}
                  onChange={(e) => setTenant(e.target.value)}
                />
              )}
            </Field>
            <Field label="Entra application ID" required>
              {(props) => (
                <TextInput
                  {...props}
                  required
                  value={application}
                  onChange={(e) => setApplication(e.target.value)}
                />
              )}
            </Field>
          </>
        ) : null}
        <Field label="Provider credential" required hint={CREDENTIAL_HINT[kind]}>
          {(props) => (
            <TextInput
              {...props}
              required
              type="password"
              autoComplete="off"
              maxLength={4096}
              value={token}
              onChange={(event) => setToken(event.target.value)}
            />
          )}
        </Field>
      </form>
    </Dialog>
  );
}
