import { useInfiniteQuery, useMutation, useQueryClient } from "@tanstack/react-query";
import { useState, type FormEvent } from "react";
import { Link } from "react-router";
import { ProviderIcon } from "@/components/domain/ProviderIcon";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog, Dialog } from "@/components/ui/Dialog";
import { Field, Select, TextInput } from "@/components/ui/Form";
import { Panel, PanelHeader } from "@/components/ui/Panel";
import { InlineNotice, LoadingState } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { api } from "@/lib/api/client";
import { errorMessage } from "@/lib/api/errors";
import type { ingestion } from "@/lib/api/generated";
import { useTenantKey } from "@/lib/api/queryKeys";
import type { Page } from "@/lib/api/types";
import { formatCount, formatMoney } from "@/lib/format";
import { providerForSource } from "@/lib/providers";
import { SOURCE_KIND_LABEL, type RemoteKind } from "../api";

type Schemas = ingestion.components["schemas"];
type Connection = Schemas["Connection"];
type ConnectionCreate = Schemas["ConnectionCreate"];
const PATH = "/api/v1/ingestion/connections";
const FAILURE_MESSAGE: Record<NonNullable<Connection["failure"]>, string> = {
  invalid_credentials: "The credential was rejected. Check its permissions, then reconnect.",
  invalid_report: "The provider returned an unsupported usage report.",
  not_licensed: "Ingestion is not licensed for this organization.",
  provider_unavailable: "The provider report is unavailable. Sync will retry automatically.",
};

export function AccountConnections({ canManage }: { canManage: boolean }) {
  const key = useTenantKey();
  const cache = useQueryClient();
  const toast = useToast();
  const [adding, setAdding] = useState(false);
  const [removing, setRemoving] = useState<Connection | null>(null);
  const connections = useInfiniteQuery({
    queryKey: key("ingestion", "connections"),
    initialPageParam: null as string | null,
    queryFn: ({ pageParam, signal }) =>
      api<Page<Connection>>(PATH, { query: { cursor: pageParam }, signal }),
    getNextPageParam: (page) => page.next_cursor,
    refetchInterval: 15000,
  });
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
        subtitle="Sync organization-level usage reports from GitHub Copilot or OpenAI. These reports do not contain individual sessions."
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
          description={`Remove ${removing.name} and its stored report and credential? Any registered agent remains in the registry.`}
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
  const report = item.report;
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
            : report
              ? "Synced"
              : "Waiting for first sync"}
        </p>
        {report ? (
          <>
            <p className="text-muted">
              Report: {report.start_day} to {report.end_day}
            </p>
            {report.requests !== null &&
            report.input_tokens !== null &&
            report.output_tokens !== null ? (
              <p>
                {formatCount(report.requests)} completion requests ·{" "}
                {formatCount(report.input_tokens)} input tokens ·{" "}
                {formatCount(report.output_tokens)} output tokens
              </p>
            ) : null}
            {report.usd_amount !== null ? (
              <p>{formatMoney(report.usd_amount, "USD")} billed across OpenAI API products</p>
            ) : null}
            {report.active_users !== null ? (
              <p>
                {formatCount(report.active_users)} active users on {report.end_day}
              </p>
            ) : null}
          </>
        ) : null}
      </div>
      <div className="flex items-center gap-3">
        {item.agent_id ? (
          <Link className="text-sm hover:underline" to={`/registry/${item.agent_id}`}>
            Open agent
          </Link>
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

function ConnectDialog({ onClose }: { onClose: () => void }) {
  const [kind, setKind] = useState<RemoteKind>("github_copilot");
  const [name, setName] = useState("");
  const [organization, setOrganization] = useState("");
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
  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    create.mutate({
      kind,
      name: name.trim(),
      organization: isGitHub ? organization.trim() : null,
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
              onChange={(event) =>
                setKind(event.target.value === "openai" ? "openai" : "github_copilot")
              }
            >
              <option value="github_copilot">GitHub Copilot</option>
              <option value="openai">OpenAI API</option>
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
          <Field label="GitHub organization slug" required>
            {(props) => (
              <TextInput
                {...props}
                required
                maxLength={39}
                value={organization}
                onChange={(event) => setOrganization(event.target.value)}
              />
            )}
          </Field>
        ) : null}
        <Field
          label="Provider credential"
          required
          hint={
            isGitHub
              ? "Use a credential with permission to view the organization’s Copilot metrics."
              : "Use an OpenAI organization Admin API key."
          }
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
      </form>
    </Dialog>
  );
}
