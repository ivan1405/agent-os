import { Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { VersionText } from "@/components/domain/Agent";
import { StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, Select, TextArea, TextInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Panel, PanelFooter } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, InlineNotice } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";
import { VISIBILITY_LABEL } from "@/features/registry/api";
import { SimilarAgentsWarning } from "@/features/registry/components/SimilarAgentsWarning";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatRelative } from "@/lib/format";
import {
  useCreateDraft,
  useDrafts,
  useStudioOptions,
  type DraftVisibility,
  type StudioOptions,
} from "../api";

export function StudioListPage() {
  const drafts = useDrafts();
  const canWrite = useCan("studio.draft.write");
  const [open, setOpen] = useState(false);
  return (
    <PageFrame title="Studio">
      <PageHeader
        title="Studio"
        description="Build native agents: write instructions, choose tools, publish a version and test it in the playground."
        actions={
          canWrite ? (
            <Button
              variant="primary"
              icon={<Plus aria-hidden="true" />}
              onClick={() => setOpen(true)}
            >
              New agent
            </Button>
          ) : null
        }
      />
      <Panel>
        <QueryView
          query={drafts}
          moduleName="Studio"
          isEmpty={(d) => d.items.length === 0}
          empty={
            <EmptyState
              title="No drafts yet"
              action={
                canWrite ? (
                  <Button variant="primary" onClick={() => setOpen(true)}>
                    New agent
                  </Button>
                ) : null
              }
            >
              Create an agent to start a draft.
            </EmptyState>
          }
        >
          {(data) => (
            <>
              <Table label="Drafts">
                <thead>
                  <tr>
                    <TH>Agent</TH>
                    <TH>Draft</TH>
                    <TH>Latest version</TH>
                    <TH>Validation</TH>
                    <TH>Last saved</TH>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((d) => (
                    <TR key={d.id}>
                      <TD>
                        <Link to={`/studio/${d.id}`} className="font-semibold hover:underline">
                          {d.name}
                        </Link>
                      </TD>
                      <TD className="code text-xs">r{d.revision}</TD>
                      <TD>
                        <VersionText version={d.latest_version} />
                      </TD>
                      <TD>
                        <StatusPill tone={d.valid ? "ok" : "warn"}>
                          {d.valid ? "Ready to publish" : "Needs fixes"}
                        </StatusPill>
                      </TD>
                      <TD>{formatRelative(d.updated_at)}</TD>
                    </TR>
                  ))}
                </tbody>
              </Table>
              <PanelFooter>{data.items.length} drafts</PanelFooter>
            </>
          )}
        </QueryView>
      </Panel>
      {open ? <NewAgentDialog onClose={() => setOpen(false)} /> : null}
    </PageFrame>
  );
}

const INPUT_SCHEMA = {
  type: "object",
  properties: { text: { type: "string", description: "What the agent should work on." } },
  required: ["text"],
  additionalProperties: false,
};

/**
 * New drafts start with a single text input; the model is chosen in the editor. Only the simulated
 * `local` provider, offered with sample data, starts them publishable on its first model.
 */
function starter(options: StudioOptions | undefined) {
  const provider = options?.providers[0];
  return provider === "local"
    ? {
        model: { provider, model: options?.local_models[0] ?? "deterministic" },
        input_schema: INPUT_SCHEMA,
      }
    : { input_schema: INPUT_SCHEMA };
}

function NewAgentDialog({ onClose }: { onClose: () => void }) {
  const [form, setForm] = useState({
    name: "",
    description: "",
    instructions: "",
    visibility: "private" as DraftVisibility,
  });
  const create = useCreateDraft();
  const options = useStudioOptions();
  const navigate = useNavigate();
  const toast = useToast();
  const errors = fieldErrors(create.error);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    create.mutate(
      { ...starter(options.data), ...form },
      {
        onSuccess: (draft) => {
          toast.success(`Draft created for ${draft.name}.`);
          onClose();
          navigate(`/studio/${draft.id}`);
        },
      },
    );
  };
  return (
    <Dialog
      open
      onOpenChange={(open) => !open && onClose()}
      title="New agent"
      description="Creates a draft. Nothing is published until you publish a version."
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" type="submit" form="new-agent" loading={create.isPending}>
            Create draft
          </Button>
        </>
      }
    >
      <form id="new-agent" onSubmit={submit} className="flex flex-col gap-4" noValidate>
        {create.isError && !Object.keys(errors).length ? (
          <InlineNotice tone="bad">{errorMessage(create.error)}</InlineNotice>
        ) : null}
        <Field label="Name" required error={errors.name}>
          {(p) => (
            <TextInput
              {...p}
              value={form.name}
              onChange={(e) => setForm({ ...form, name: e.target.value })}
            />
          )}
        </Field>
        <Field label="Description" error={errors.description}>
          {(p) => (
            <TextArea
              {...p}
              className="min-h-16"
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
            />
          )}
        </Field>
        <SimilarAgentsWarning input={{ name: form.name, description: form.description }} />
        <Field
          label="Instructions"
          error={errors.instructions}
          hint="You can refine these in the editor."
        >
          {(p) => (
            <TextArea
              {...p}
              className="code min-h-24 text-[12.5px]"
              value={form.instructions}
              onChange={(e) => setForm({ ...form, instructions: e.target.value })}
            />
          )}
        </Field>
        <Field label="Visibility" error={errors.visibility}>
          {(p) => (
            <Select
              {...p}
              value={form.visibility}
              onChange={(e) => setForm({ ...form, visibility: e.target.value as DraftVisibility })}
            >
              {(Object.keys(VISIBILITY_LABEL) as DraftVisibility[]).map((v) => (
                <option key={v} value={v}>
                  {VISIBILITY_LABEL[v]}
                </option>
              ))}
            </Select>
          )}
        </Field>
      </form>
    </Dialog>
  );
}
