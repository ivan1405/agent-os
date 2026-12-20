import { useMutation, useQueryClient } from "@tanstack/react-query";
import { ExternalLink } from "lucide-react";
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
  useConnectionProviders,
  useConnectionScopes,
  type Connection,
  type ConnectionCreate,
  type RemoteKind,
  type SignInKind,
} from "../api";

const FAILURE_MESSAGE: Record<NonNullable<Connection["failure"]>, string> = {
  invalid_credentials: "The credential was rejected. Check its permissions, then reconnect.",
  invalid_report: "The provider returned an unsupported or oversized agent inventory.",
  not_licensed: "Ingestion is not licensed for this organization.",
  provider_unavailable: "The provider inventory is unavailable. Sync will retry automatically.",
  sign_in_unavailable:
    "Sign-in for this provider is no longer set up. Ask your administrator, or reconnect with Advanced.",
};

const SIGN_IN_EXPIRED =
  "Your sign-in expired or was revoked. Remove this connection and sign in again.";

/** How a nontechnical user connects each provider. */
const PROVIDERS: Record<
  RemoteKind,
  { label: string; signIn?: { kind: SignInKind; button: string; vendor: string }; key?: KeyHelp }
> = {
  copilot_studio: {
    label: "Microsoft Copilot Studio",
    signIn: { kind: "copilot_studio", button: "Sign in with Microsoft", vendor: "Microsoft" },
  },
  github_copilot: {
    label: "GitHub Copilot",
    signIn: { kind: "github_copilot", button: "Sign in with GitHub", vendor: "GitHub" },
  },
  openai: {
    label: "OpenAI",
    key: {
      url: "https://platform.openai.com/api-keys",
      link: "Open OpenAI API keys",
      help: "OpenAI doesn’t offer “Sign in with OpenAI” for agents yet. Create a key in your OpenAI project, copy it, and paste it here. Agent OS only reads the names and descriptions of agents built with the OpenAI Agents API; ChatGPT GPTs aren’t included.",
    },
  },
  anthropic: {
    label: "Claude",
    key: {
      url: "https://platform.claude.com/keys/api-keys",
      link: "Open Claude Console API keys",
      help: "Claude sign-in doesn’t give access to Managed Agents, so a key is needed. In the Claude Console, create a key in the workspace that holds your agents, copy it, and paste it here. Claude.ai projects aren’t included.",
    },
  },
};

type KeyHelp = { url: string; link: string; help: string };

const ADVANCED_HINT: Record<RemoteKind, string> = {
  github_copilot:
    "Use a GitHub token with Contents read access, and Enterprise AI controls read access for enterprise discovery.",
  openai: "Use a project API key for the OpenAI Agents API.",
  anthropic: "Use a Claude workspace API key with Managed Agents access.",
  copilot_studio: "Use the client secret of a Dataverse application user with Agent read access.",
};

function uniqueName(base: string, taken: Set<string>): string {
  if (!taken.has(base)) return base;
  for (let n = 2; ; n += 1) if (!taken.has(`${base} (${n})`)) return `${base} (${n})`;
}

export function AccountConnections({ canManage }: { canManage: boolean }) {
  const key = useTenantKey();
  const cache = useQueryClient();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<Connection | null>(null);
  const [scoping, setScoping] = useState<Connection | null>(null);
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
            choose={canManage ? () => setScoping(item) : undefined}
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
      {adding ? (
        <ConnectDialog
          taken={new Set(items.map((item) => item.name))}
          onClose={() => setAdding(false)}
        />
      ) : null}
      {scoping ? (
        <Dialog
          open
          onOpenChange={(open) => {
            if (!open) setScoping(null);
          }}
          title={scopeTitle(scoping.kind)}
          description="Agent OS syncs the agents found there every few hours."
        >
          <ScopePicker connection={scoping} onDone={() => setScoping(null)} />
        </Dialog>
      ) : null}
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

export function scopeTitle(kind: RemoteKind): string {
  return kind === "copilot_studio" ? "Choose a Copilot Studio environment" : "Choose what to sync";
}

function ConnectionRow({
  item,
  remove,
  choose,
}: {
  item: Connection;
  remove?: () => void;
  choose?: () => void;
}) {
  const status = item.needs_scope
    ? item.kind === "copilot_studio"
      ? "Signed in · choose an environment to start syncing"
      : "Signed in · choose an organization to start syncing"
    : item.failure
      ? item.sign_in && item.failure === "invalid_credentials"
        ? SIGN_IN_EXPIRED
        : FAILURE_MESSAGE[item.failure]
      : item.last_sync_at
        ? `Synced · ${item.agents.length} ${item.agents.length === 1 ? "agent" : "agents"}`
        : "Waiting for first sync";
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
          {item.account ? ` · signed in as ${item.account}` : ""}
        </p>
        <p className="text-muted">{status}</p>
      </div>
      <div className="flex items-center gap-3">
        {item.needs_scope && choose ? (
          <Button size="sm" variant="primary" onClick={choose}>
            {item.kind === "copilot_studio" ? "Choose environment" : "Choose organization"}
          </Button>
        ) : null}
        {remove ? (
          <Button size="sm" onClick={remove} aria-label={`Remove ${item.name}`}>
            Remove
          </Button>
        ) : null}
      </div>
    </div>
  );
}

/** Lists the environments or organizations a signed-in account can sync and saves the choice. */
export function ScopePicker({
  connection,
  onDone,
}: {
  connection: Connection;
  onDone: (saved: Connection) => void;
}) {
  const scopes = useConnectionScopes(connection.id);
  const [value, setValue] = useState("");
  const [repository, setRepository] = useState("");
  const key = useTenantKey();
  const cache = useQueryClient();
  const toast = useToast();
  const save = useMutation({
    mutationFn: () =>
      api<Connection>(`${PATH}/${encodeURIComponent(connection.id)}/scope`, {
        method: "PUT",
        body: { value, repository: repository.trim() || null },
      }),
    onSuccess: (saved) => {
      toast.success(`${saved.name} connected. The first sync will start shortly.`);
      onDone(saved);
      return cache.invalidateQueries({ queryKey: key("ingestion") });
    },
  });
  const isGitHub = connection.kind === "github_copilot";
  const items = scopes.data?.items ?? [];
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    save.mutate();
  }
  return (
    <form className="space-y-4" onSubmit={submit} aria-label={scopeTitle(connection.kind)}>
      {scopes.isPending ? <LoadingState label="Loading options" rows={2} /> : null}
      {scopes.isError ? <InlineNotice tone="bad">{errorMessage(scopes.error)}</InlineNotice> : null}
      {save.isError ? <InlineNotice tone="bad">{errorMessage(save.error)}</InlineNotice> : null}
      {scopes.isSuccess && !items.length ? (
        <InlineNotice tone="warn">
          {connection.kind === "copilot_studio"
            ? "This Microsoft account has no Power Platform environments it can open."
            : "This GitHub account has no organizations that granted access to Agent OS."}
        </InlineNotice>
      ) : null}
      {items.length ? (
        <fieldset className="space-y-2">
          <legend className="sr-only">{scopeTitle(connection.kind)}</legend>
          {items.map((item) => (
            <label
              key={item.value}
              className="flex cursor-pointer items-start gap-3 rounded-md border border-line p-3 text-sm"
            >
              <input
                type="radio"
                name="connection-scope"
                className="mt-1"
                value={item.value}
                checked={value === item.value}
                onChange={() => setValue(item.value)}
              />
              <span>
                <span className="block font-semibold">{item.label}</span>
                {item.description ? (
                  <span className="block text-muted">{item.description}</span>
                ) : null}
              </span>
            </label>
          ))}
        </fieldset>
      ) : null}
      {isGitHub && items.length ? (
        <Field
          label="Only one repository (optional)"
          hint="Leave empty to sync the agents shared across the whole organization."
        >
          {(props) => (
            <TextInput
              {...props}
              maxLength={100}
              placeholder="repository-name"
              value={repository}
              onChange={(event) => setRepository(event.target.value)}
            />
          )}
        </Field>
      ) : null}
      <div className="flex justify-end">
        <Button type="submit" variant="primary" loading={save.isPending} disabled={!value}>
          Start syncing
        </Button>
      </div>
    </form>
  );
}

function ConnectDialog({ taken, onClose }: { taken: Set<string>; onClose: () => void }) {
  const [kind, setKind] = useState<RemoteKind>("copilot_studio");
  const [advanced, setAdvanced] = useState(false);
  const provider = PROVIDERS[kind];
  const providers = useConnectionProviders();
  const signIn = providers.data?.items.find((item) => item.kind === kind)?.sign_in;
  const toast = useToast();
  const start = useMutation({
    mutationFn: (signInKind: SignInKind) =>
      api<{ authorization_url: string }>(`${PATH}/sign-in`, {
        method: "POST",
        body: { kind: signInKind },
      }),
    onSuccess: ({ authorization_url }) => window.location.assign(authorization_url),
    onError: (error) => toast.error(errorMessage(error)),
  });
  return (
    <Dialog
      open
      onOpenChange={(open) => {
        if (!open) onClose();
      }}
      title="Connect an account"
      description="Choose where your agents live. Credentials are encrypted and never shown again."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          {provider.key || advanced ? (
            <Button form="account-connection-form" type="submit" variant="primary">
              Connect
            </Button>
          ) : null}
        </>
      }
    >
      <div className="space-y-4">
        <Field label="Provider">
          {(props) => (
            <Select
              {...props}
              value={kind}
              onChange={(event) => {
                setKind(event.target.value as RemoteKind);
                setAdvanced(false);
              }}
            >
              {(Object.keys(PROVIDERS) as RemoteKind[]).map((value) => (
                <option key={value} value={value}>
                  {PROVIDERS[value].label}
                </option>
              ))}
            </Select>
          )}
        </Field>
        {provider.signIn && !advanced ? (
          <div className="space-y-3">
            <Button
              variant="primary"
              className="w-full justify-center"
              loading={start.isPending}
              disabled={signIn !== "available"}
              aria-describedby={signIn === "needs_setup" ? "sign-in-setup" : undefined}
              onClick={() => provider.signIn && start.mutate(provider.signIn.kind)}
            >
              {provider.signIn.button}
            </Button>
            {signIn === "available" ? (
              <p className="text-sm text-muted">
                {kind === "copilot_studio"
                  ? "You’ll sign in with your work account, then pick the environment whose Copilot Studio agents to sync."
                  : "You’ll approve read access on GitHub, then pick the organization whose Copilot agents to sync."}
              </p>
            ) : null}
            {signIn === "needs_setup" ? (
              <InlineNotice tone="warn">
                <span id="sign-in-setup">
                  {`Sign in with ${provider.signIn.vendor} needs a one-time setup by your Agent OS administrator. Until then, use Advanced to connect with technical credentials.`}
                </span>
              </InlineNotice>
            ) : null}
            {providers.isError ? (
              <InlineNotice tone="bad">{errorMessage(providers.error)}</InlineNotice>
            ) : null}
          </div>
        ) : null}
        {provider.signIn ? (
          <Button size="sm" variant="ghost" onClick={() => setAdvanced((value) => !value)}>
            {advanced ? "Back to sign-in" : "Advanced"}
          </Button>
        ) : null}
        {provider.key || advanced ? (
          <CredentialForm
            key={kind}
            kind={kind}
            advanced={advanced}
            setAdvanced={setAdvanced}
            defaultName={uniqueName(provider.label, taken)}
            onClose={onClose}
          />
        ) : null}
      </div>
    </Dialog>
  );
}

function CredentialForm({
  kind,
  advanced,
  setAdvanced,
  defaultName,
  onClose,
}: {
  kind: RemoteKind;
  advanced: boolean;
  setAdvanced: (value: boolean) => void;
  defaultName: string;
  onClose: () => void;
}) {
  const [name, setName] = useState(defaultName);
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
  const help = PROVIDERS[kind].key;
  const isGitHub = kind === "github_copilot";
  const isStudio = kind === "copilot_studio";
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!token || !name.trim()) return;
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
    <form id="account-connection-form" className="space-y-4" onSubmit={submit}>
      {create.isError ? <InlineNotice tone="bad">{errorMessage(create.error)}</InlineNotice> : null}
      {help && !advanced ? (
        <div className="space-y-2 text-sm">
          <p className="text-muted">{help.help}</p>
          <a
            className="inline-flex items-center gap-1 font-semibold text-accent-text hover:underline"
            href={help.url}
            target="_blank"
            rel="noreferrer noopener"
          >
            {help.link}
            <ExternalLink aria-hidden="true" className="size-3 shrink-0" />
          </a>
        </div>
      ) : null}
      {advanced ? (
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
      ) : null}
      {advanced && isGitHub ? (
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
      {advanced && isStudio ? (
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
      <Field
        label={help ? "API key" : "Provider credential"}
        required
        hint={advanced ? ADVANCED_HINT[kind] : undefined}
      >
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
      {help ? (
        <Button size="sm" variant="ghost" onClick={() => setAdvanced(!advanced)}>
          {advanced ? "Hide advanced options" : "Advanced"}
        </Button>
      ) : null}
    </form>
  );
}
