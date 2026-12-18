import { useState, type FormEvent } from "react";
import { useLocation, useNavigate } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { Button, ButtonLink } from "@/components/ui/Button";
import { Field, Select, TextArea, TextInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Panel, PanelFooter } from "@/components/ui/Panel";
import { InlineNotice, PermissionDenied } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { UnsavedChangesDialog } from "@/components/ui/UnsavedChangesDialog";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { useUnsavedChanges } from "@/lib/hooks/useUnsavedChanges";
import {
  useAgentFacets,
  useRegisterAgent,
  type AgentProtocol,
  type RegisterAgentRequest,
} from "../api";

export interface RegisterPrefill {
  name?: string;
  description?: string;
  endpoint_url?: string;
  version?: string;
  protocol?: AgentProtocol;
  card_url?: string | null;
}

const EMPTY = {
  name: "",
  description: "",
  team: "",
  endpoint_url: "",
  protocol: "a2a" as AgentProtocol,
  version: "1.0.0",
  tags: "",
};

export function RegisterAgentPage() {
  const canWrite = useCan("registry.agents.register");
  return (
    <PageFrame title="Register agent">
      <PageHeader
        title="Register agent"
        description="Add an agent that runs outside Agent OS so it is visible, owned and governed here."
      />
      {canWrite ? <RegisterForm /> : <PermissionDenied what="registering agents" />}
    </PageFrame>
  );
}

export function RegisterForm({
  prefill,
  onCancelTo = "/registry",
}: {
  prefill?: RegisterPrefill;
  onCancelTo?: string;
}) {
  const location = useLocation();
  const fromState = (location.state as { prefill?: RegisterPrefill } | null)?.prefill;
  const initial = { ...EMPTY, ...(prefill ?? fromState) };
  const [form, setForm] = useState(initial);
  const [submitted, setSubmitted] = useState(false);
  const facets = useAgentFacets();
  const register = useRegisterAgent();
  const navigate = useNavigate();
  const toast = useToast();
  const dirty = !submitted && JSON.stringify(form) !== JSON.stringify(initial);
  const blocker = useUnsavedChanges(dirty);
  const errors = fieldErrors(register.error);
  const update = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));

  const submit = (event: FormEvent) => {
    event.preventDefault();
    const body: RegisterAgentRequest = {
      name: form.name,
      description: form.description,
      team: form.team,
      endpoint_url: form.endpoint_url.trim(),
      protocol: form.protocol,
      version: form.version.trim(),
      tags: form.tags
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean),
      card_url: initial.card_url ?? null,
    };
    register.mutate(body, {
      onSuccess: (agent) => {
        setSubmitted(true);
        toast.success(
          `${agent.name} registered. It's in review until an admin approves it for a channel.`,
        );
        navigate(`/registry/${agent.id}`);
      },
    });
  };

  return (
    <Panel>
      <form onSubmit={submit} noValidate>
        <div className="grid gap-4 p-4 md:grid-cols-2">
          {register.isError && !Object.keys(errors).length ? (
            <div className="md:col-span-2">
              <InlineNotice tone="bad">{errorMessage(register.error)}</InlineNotice>
            </div>
          ) : null}
          <Field label="Name" required error={errors.name}>
            {(p) => (
              <TextInput
                {...p}
                value={form.name}
                onChange={(e) => update({ name: e.target.value })}
              />
            )}
          </Field>
          <Field label="Owning team" required error={errors.team}>
            {(p) => (
              <Select {...p} value={form.team} onChange={(e) => update({ team: e.target.value })}>
                <option value="">Choose a team</option>
                {(facets.data?.teams ?? []).map((t) => (
                  <option key={t} value={t}>
                    {t}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field
            label="Description"
            className="md:col-span-2"
            hint="What the agent does and who it's for."
          >
            {(p) => (
              <TextArea
                {...p}
                className="min-h-20"
                value={form.description}
                onChange={(e) => update({ description: e.target.value })}
              />
            )}
          </Field>
          <Field label="Protocol" required>
            {(p) => (
              <Select
                {...p}
                value={form.protocol}
                onChange={(e) => update({ protocol: e.target.value as AgentProtocol })}
              >
                <option value="a2a">A2A</option>
                <option value="mcp">MCP</option>
                <option value="openapi">OpenAPI</option>
              </Select>
            )}
          </Field>
          <Field label="Version" hint="As published by the agent's owner.">
            {(p) => (
              <TextInput
                {...p}
                className="code"
                value={form.version}
                onChange={(e) => update({ version: e.target.value })}
              />
            )}
          </Field>
          <Field
            label="Endpoint URL"
            required
            className="md:col-span-2"
            error={errors.endpoint_url}
            hint="Must use HTTPS."
          >
            {(p) => (
              <TextInput
                {...p}
                type="url"
                inputMode="url"
                className="code"
                placeholder="https://"
                value={form.endpoint_url}
                onChange={(e) => update({ endpoint_url: e.target.value })}
              />
            )}
          </Field>
          <Field
            label="Tags"
            className="md:col-span-2"
            hint="Comma-separated, for example: finance, erp"
          >
            {(p) => (
              <TextInput
                {...p}
                value={form.tags}
                onChange={(e) => update({ tags: e.target.value })}
              />
            )}
          </Field>
        </div>
        <PanelFooter className="justify-end">
          <span className="mr-auto">
            New agents start in review; nothing is published until an admin approves it.
          </span>
          <ButtonLink to={onCancelTo}>Cancel</ButtonLink>
          <Button type="submit" variant="primary" loading={register.isPending}>
            Register agent
          </Button>
        </PanelFooter>
      </form>
      <UnsavedChangesDialog blocker={blocker} />
    </Panel>
  );
}
