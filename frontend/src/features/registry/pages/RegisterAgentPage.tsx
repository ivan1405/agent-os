import { useEffect, useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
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
  PROTOCOL_LABEL,
  VISIBILITY_LABEL,
  useAgentTeams,
  useRegisterAgent,
  type AgentProtocol,
  type AgentRegistration,
  type Visibility,
} from "../api";
import { SimilarAgentsWarning } from "../components/SimilarAgentsWarning";

const EMPTY = {
  name: "",
  kind: "external" as AgentRegistration["kind"],
  description: "",
  team: "",
  visibility: "tenant" as Visibility,
  lifecycle: "active" as AgentRegistration["lifecycle"],
  protocol: "a2a" as AgentProtocol | "",
  endpoint_url: "",
  provider: "",
  tags: "",
  capabilities: "",
};

const list = (text: string) =>
  text
    .split(",")
    .map((t) => t.trim())
    .filter(Boolean);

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

function RegisterForm() {
  const [form, setForm] = useState(EMPTY);
  const [attempted, setAttempted] = useState(false);
  const [registered, setRegistered] = useState<string | null>(null);
  const teams = useAgentTeams();
  const register = useRegisterAgent();
  const navigate = useNavigate();
  const toast = useToast();
  const dirty = !registered && JSON.stringify(form) !== JSON.stringify(EMPTY);
  const blocker = useUnsavedChanges(dirty);
  // Navigate once the cleared form has re-rendered, so the unsaved-changes guard lets it through.
  useEffect(() => {
    if (registered) navigate(`/registry/${registered}`);
  }, [registered, navigate]);
  const update = (patch: Partial<typeof form>) => setForm((f) => ({ ...f, ...patch }));

  const local: Record<string, string> = {};
  if (!form.name.trim()) local.name = "Enter a name.";
  if (!form.description.trim()) local.description = "Enter a description.";
  if (form.endpoint_url.trim() && !/^https:\/\//i.test(form.endpoint_url.trim()))
    local.endpoint_url = "Use an https:// URL.";
  const errors = { ...fieldErrors(register.error), ...(attempted ? local : {}) };

  const submit = (event: FormEvent) => {
    event.preventDefault();
    setAttempted(true);
    if (Object.keys(local).length) return;
    const body: AgentRegistration = {
      kind: form.kind,
      name: form.name.trim(),
      description: form.description.trim(),
      team: form.team.trim() || null,
      visibility: form.visibility,
      lifecycle: form.lifecycle,
      protocol: form.protocol || null,
      endpoint_url: form.endpoint_url.trim() || null,
      provider: form.provider.trim() || null,
      tags: list(form.tags).map((t) => t.toLowerCase()),
      capabilities: list(form.capabilities),
    };
    register.mutate(body, {
      onSuccess: (agent) => {
        toast.success(`${agent.name} registered.`);
        setRegistered(agent.id);
      },
    });
  };

  return (
    <Panel>
      <form onSubmit={submit} noValidate>
        <div className="grid gap-4 p-4 md:grid-cols-2">
          {register.isError && !Object.keys(fieldErrors(register.error)).length ? (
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
          <Field label="Source" required error={errors.kind}>
            {(p) => (
              <Select
                {...p}
                value={form.kind}
                onChange={(e) => update({ kind: e.target.value as AgentRegistration["kind"] })}
              >
                <option value="external">External: your team runs it elsewhere</option>
                <option value="partner">Partner: a vendor runs it for you</option>
              </Select>
            )}
          </Field>
          <Field
            label="Description"
            required
            className="md:col-span-2"
            error={errors.description}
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
          <div className="empty:hidden md:col-span-2">
            <SimilarAgentsWarning
              input={{
                name: form.name,
                description: form.description,
                capabilities: list(form.capabilities),
                tags: list(form.tags).map((tag) => tag.toLowerCase()),
              }}
            />
          </div>
          <Field label="Owning team" error={errors.team}>
            {(p) => (
              <>
                <TextInput
                  {...p}
                  list="registry-teams"
                  value={form.team}
                  onChange={(e) => update({ team: e.target.value })}
                />
                <datalist id="registry-teams">
                  {teams.map((t) => (
                    <option key={t} value={t} />
                  ))}
                </datalist>
              </>
            )}
          </Field>
          <Field label="Visibility" error={errors.visibility}>
            {(p) => (
              <Select
                {...p}
                value={form.visibility}
                onChange={(e) => update({ visibility: e.target.value as Visibility })}
              >
                {(Object.keys(VISIBILITY_LABEL) as Visibility[]).map((v) => (
                  <option key={v} value={v}>
                    {VISIBILITY_LABEL[v]}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Protocol" error={errors.protocol}>
            {(p) => (
              <Select
                {...p}
                value={form.protocol}
                onChange={(e) => update({ protocol: e.target.value as AgentProtocol | "" })}
              >
                <option value="">Not declared</option>
                {(Object.keys(PROTOCOL_LABEL) as AgentProtocol[]).map((v) => (
                  <option key={v} value={v}>
                    {PROTOCOL_LABEL[v]}
                  </option>
                ))}
              </Select>
            )}
          </Field>
          <Field label="Lifecycle" error={errors.lifecycle}>
            {(p) => (
              <Select
                {...p}
                value={form.lifecycle}
                onChange={(e) =>
                  update({ lifecycle: e.target.value as AgentRegistration["lifecycle"] })
                }
              >
                <option value="active">Active</option>
                <option value="draft">Draft</option>
              </Select>
            )}
          </Field>
          <Field
            label="Endpoint URL"
            className="md:col-span-2"
            error={errors.endpoint_url}
            hint="Must use HTTPS. Agent OS records it; it never calls external agents."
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
          <Field label="Provider" error={errors.provider} hint="Who runs it, for example a vendor.">
            {(p) => (
              <TextInput
                {...p}
                value={form.provider}
                onChange={(e) => update({ provider: e.target.value })}
              />
            )}
          </Field>
          <Field label="Tags" error={errors.tags} hint="Comma-separated, for example: finance, erp">
            {(p) => (
              <TextInput
                {...p}
                value={form.tags}
                onChange={(e) => update({ tags: e.target.value })}
              />
            )}
          </Field>
          <Field
            label="Capabilities"
            className="md:col-span-2"
            error={errors.capabilities}
            hint="Comma-separated, for example: invoice-matching, vendor-lookup"
          >
            {(p) => (
              <TextInput
                {...p}
                value={form.capabilities}
                onChange={(e) => update({ capabilities: e.target.value })}
              />
            )}
          </Field>
        </div>
        <PanelFooter className="justify-end">
          <span className="mr-auto">
            The agent is listed right away; channels still need an approved version.
          </span>
          <ButtonLink to="/registry">Cancel</ButtonLink>
          <Button type="submit" variant="primary" loading={register.isPending}>
            Register agent
          </Button>
        </PanelFooter>
      </form>
      <UnsavedChangesDialog blocker={blocker} />
    </Panel>
  );
}
