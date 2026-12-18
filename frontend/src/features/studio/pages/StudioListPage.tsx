import { Plus } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { AgentStatusPill } from "@/components/domain/Agent";
import { Button } from "@/components/ui/Button";
import { Dialog } from "@/components/ui/Dialog";
import { Field, TextArea, TextInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Panel, PanelFooter } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, InlineNotice } from "@/components/ui/States";
import { Table, TD, TH, TR } from "@/components/ui/Table";
import { useToast } from "@/components/ui/Toast";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatRelative } from "@/lib/format";
import { useAgentFacets } from "@/features/registry/api";
import { useCreateDraft, useDrafts } from "../api";

export function StudioListPage() {
  const drafts = useDrafts();
  const canWrite = useCan("studio.draft.write");
  const [open, setOpen] = useState(false);
  return (
    <PageFrame title="Studio">
      <PageHeader
        title="Studio"
        description="Build native agents: write instructions, choose tools, test in the playground and publish a version."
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
                    <TH className="hidden md:table-cell">Based on</TH>
                    <TH>Agent status</TH>
                    <TH className="hidden md:table-cell">Owner</TH>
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
                      <TD className="code text-xs">{d.draft_version}</TD>
                      <TD className="code hidden text-xs md:table-cell">{d.base_version ?? "—"}</TD>
                      <TD>
                        <AgentStatusPill status={d.status} />
                      </TD>
                      <TD className="hidden md:table-cell">
                        {d.owner.name} · {d.team}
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
      <NewAgentDialog open={open} onOpenChange={setOpen} />
    </PageFrame>
  );
}

function NewAgentDialog({
  open,
  onOpenChange,
}: {
  open: boolean;
  onOpenChange: (open: boolean) => void;
}) {
  const [form, setForm] = useState({ name: "", team: "", description: "" });
  const create = useCreateDraft();
  const facets = useAgentFacets();
  const navigate = useNavigate();
  const toast = useToast();
  const errors = fieldErrors(create.error);
  const submit = (event: FormEvent) => {
    event.preventDefault();
    create.mutate(form, {
      onSuccess: (draft) => {
        toast.success(`Draft created for ${draft.name}.`);
        onOpenChange(false);
        navigate(`/studio/${draft.id}`);
      },
    });
  };
  return (
    <Dialog
      open={open}
      onOpenChange={onOpenChange}
      title="New agent"
      description="Creates a draft. Nothing is published until you publish a version."
      footer={
        <>
          <Button onClick={() => onOpenChange(false)}>Cancel</Button>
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
        <Field label="Team">
          {(p) => (
            <TextInput
              {...p}
              list="studio-teams"
              value={form.team}
              onChange={(e) => setForm({ ...form, team: e.target.value })}
            />
          )}
        </Field>
        <datalist id="studio-teams">
          {(facets.data?.teams ?? []).map((t) => (
            <option key={t} value={t} />
          ))}
        </datalist>
        <Field label="Description">
          {(p) => (
            <TextArea
              {...p}
              className="min-h-20"
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
            />
          )}
        </Field>
      </form>
    </Dialog>
  );
}
