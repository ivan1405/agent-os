import { AlertTriangle, ShieldCheck } from "lucide-react";
import { useState, type FormEvent } from "react";
import { useNavigate } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { Chip, StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { Field, TextArea, TextInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { KeyValues, Panel, PanelFooter, PanelHeader } from "@/components/ui/Panel";
import { Segmented } from "@/components/ui/Segmented";
import { InlineNotice, PermissionDenied } from "@/components/ui/States";
import { errorMessage, fieldErrors } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { useCardPreview, type AgentCardPreview } from "../api";

export function ImportCardPage() {
  const canWrite = useCan("registry.imports.manage");
  return (
    <PageFrame title="Import Agent Card">
      <PageHeader
        title="Import Agent Card"
        description="Fetch an A2A Agent Card, review what it declares, then register the agent."
      />
      {canWrite ? <ImportFlow /> : <PermissionDenied what="importing agents" />}
    </PageFrame>
  );
}

function ImportFlow() {
  const [mode, setMode] = useState<"url" | "json">("url");
  const [url, setUrl] = useState("");
  const [json, setJson] = useState("");
  const [parseError, setParseError] = useState<string | null>(null);
  const preview = useCardPreview();
  const navigate = useNavigate();
  const errors = fieldErrors(preview.error);

  const fetchCard = (event: FormEvent) => {
    event.preventDefault();
    setParseError(null);
    if (mode === "url") {
      if (!url.trim()) return setParseError("Enter the card URL.");
      preview.mutate({ url: url.trim() });
    } else {
      try {
        preview.mutate({ card: JSON.parse(json) as unknown });
      } catch (e) {
        setParseError(`That isn't valid JSON: ${(e as Error).message}`);
      }
    }
  };

  const review = (card: AgentCardPreview) => {
    navigate("/registry/new", {
      state: {
        prefill: {
          name: card.name,
          description: card.description,
          endpoint_url: card.url,
          version: card.version,
          protocol: "a2a",
          card_url: mode === "url" ? url.trim() : null,
        },
      },
    });
  };

  const card = preview.data;
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,420px)_minmax(0,1fr)]">
      <Panel aria-labelledby="card-source">
        <PanelHeader id="card-source" title="1 · Card source" />
        <form className="flex flex-col gap-4 p-4" onSubmit={fetchCard} noValidate>
          <Segmented
            label="Card source"
            value={mode}
            onChange={setMode}
            items={[
              { value: "url", label: "From URL" },
              { value: "json", label: "Paste JSON" },
            ]}
          />
          {mode === "url" ? (
            <Field
              label="Agent Card URL"
              error={errors.url ?? parseError}
              hint="Usually https://host/.well-known/agent-card.json"
            >
              {(p) => (
                <TextInput
                  {...p}
                  type="url"
                  className="code"
                  value={url}
                  onChange={(e) => setUrl(e.target.value)}
                  placeholder="https://"
                />
              )}
            </Field>
          ) : (
            <Field label="Agent Card JSON" error={parseError}>
              {(p) => (
                <TextArea
                  {...p}
                  className="code min-h-56 text-xs"
                  value={json}
                  onChange={(e) => setJson(e.target.value)}
                />
              )}
            </Field>
          )}
          {preview.isError && !errors.url ? (
            <InlineNotice tone="bad">
              {errorMessage(preview.error)}
              {Object.entries(errors).length ? (
                <ul className="mt-1 list-disc pl-5">
                  {Object.entries(errors).map(([field, issue]) => (
                    <li key={field}>
                      <span className="code">{field}</span>: {issue}
                    </li>
                  ))}
                </ul>
              ) : null}
            </InlineNotice>
          ) : null}
          <Button type="submit" loading={preview.isPending}>
            Fetch and review
          </Button>
        </form>
      </Panel>
      <Panel aria-labelledby="card-review">
        <PanelHeader
          id="card-review"
          title="2 · Review"
          subtitle="Nothing is registered until you continue"
        />
        {card ? (
          <CardReview card={card} onContinue={() => review(card)} />
        ) : (
          <p className="p-4 text-sm text-muted">
            Fetch a card to review its endpoint, skills, authentication and warnings.
          </p>
        )}
      </Panel>
    </div>
  );
}

function CardReview({ card, onContinue }: { card: AgentCardPreview; onContinue: () => void }) {
  return (
    <>
      <div className="flex flex-col gap-4 p-4">
        {card.warnings.length ? (
          <InlineNotice tone="warn">
            <ul className="flex flex-col gap-1">
              {card.warnings.map((w) => (
                <li key={w} className="flex gap-2">
                  <AlertTriangle aria-hidden="true" className="mt-0.5 size-3.5 shrink-0" />
                  {w}
                </li>
              ))}
            </ul>
          </InlineNotice>
        ) : (
          <InlineNotice tone="ok">
            <span className="inline-flex items-center gap-2">
              <ShieldCheck aria-hidden="true" className="size-4" /> No problems found.
            </span>
          </InlineNotice>
        )}
        <div>
          <h3 className="text-lg font-semibold">{card.name}</h3>
          <p className="text-sm text-fg-2">{card.description}</p>
        </div>
        <KeyValues
          items={[
            {
              label: "Endpoint",
              value: <span className="code text-xs break-all">{card.url}</span>,
            },
            { label: "Version", value: <span className="code">{card.version}</span> },
            {
              label: "Provider",
              value: card.provider?.organization ?? (
                <span className="text-muted">Not declared</span>
              ),
            },
            { label: "A2A protocol", value: <span className="code">{card.protocol_version}</span> },
            {
              label: "Authentication",
              value: card.auth_schemes.length ? (
                card.auth_schemes.join(", ")
              ) : (
                <StatusPill tone="warn">None declared</StatusPill>
              ),
            },
            {
              label: "Capabilities",
              value:
                [
                  card.capabilities.streaming ? "Streaming" : null,
                  card.capabilities.push_notifications ? "Push notifications" : null,
                ]
                  .filter(Boolean)
                  .join(", ") || "None",
            },
          ]}
        />
        <div>
          <h4 className="mb-2 text-sm font-semibold">Skills ({card.skills.length})</h4>
          <ul className="flex flex-col divide-y divide-line-soft rounded-md border border-line">
            {card.skills.map((s) => (
              <li key={s.id} className="px-3 py-2 text-sm">
                <p className="font-medium">{s.name}</p>
                <p className="text-xs text-fg-2">{s.description}</p>
                {s.tags.length ? (
                  <div className="mt-1 flex flex-wrap gap-1">
                    {s.tags.map((t) => (
                      <Chip key={t}>{t}</Chip>
                    ))}
                  </div>
                ) : null}
              </li>
            ))}
          </ul>
        </div>
      </div>
      <PanelFooter className="justify-end">
        <span className="mr-auto">Next: choose the owning team and confirm.</span>
        <Button variant="primary" onClick={onContinue}>
          Continue to register
        </Button>
      </PanelFooter>
    </>
  );
}
