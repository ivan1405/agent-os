import { BadgeCheck, Download } from "lucide-react";
import { useCallback, useState } from "react";
import { Link } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { Chip, StatusPill } from "@/components/ui/Badge";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/Dialog";
import { FilterSelect, SearchInput } from "@/components/ui/Form";
import { PageHeader } from "@/components/ui/PageHeader";
import { Pagination } from "@/components/ui/Pagination";
import { Panel } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { EmptyState, LoadingState } from "@/components/ui/States";
import { useToast } from "@/components/ui/Toast";
import { errorMessage } from "@/lib/api/errors";
import { useCan } from "@/lib/capabilities/CapabilitiesProvider";
import { formatCount, formatRelative } from "@/lib/format";
import { useCursor, useSearchState } from "@/lib/hooks/useSearchState";
import { useSearchText } from "@/lib/hooks/useSearchText";
import { useCategories, useInstallListing, useListings, type Listing } from "../api";

const DEFAULTS: Record<"q" | "category", string> = { q: "", category: "" };

export function MarketplacePage() {
  const [s, set] = useSearchState(DEFAULTS);
  const { cursor, hasPrevious, next, previous } = useCursor();
  const commit = useCallback((q: string) => set({ q }), [set]);
  const [text, setText] = useSearchText(s.q, commit);
  const listings = useListings({ ...s, cursor });
  const categories = useCategories();
  const canInstall = useCan("marketplace.listing.install");
  const install = useInstallListing();
  const toast = useToast();
  const [pending, setPending] = useState<Listing | null>(null);

  return (
    <PageFrame title="Marketplace">
      <PageHeader
        title="Marketplace"
        description="Reusable agents and templates from your organization and trusted partners."
      />
      <div role="search" aria-label="Filter listings" className="flex flex-wrap items-center gap-2">
        <SearchInput
          label="Search the marketplace"
          placeholder="Search by name, publisher or purpose"
          value={text}
          onChange={(e) => setText(e.target.value)}
          className="w-full sm:w-80"
        />
        <FilterSelect
          label="Category"
          value={s.category}
          onChange={(category) => set({ category })}
          options={(categories.data?.items ?? []).map((c) => ({ value: c, label: c }))}
        />
      </div>
      <QueryView
        query={listings}
        moduleName="Marketplace"
        loading={
          <Panel>
            <LoadingState label="Loading listings" rows={6} />
          </Panel>
        }
        isEmpty={(d) => d.items.length === 0}
        empty={
          <Panel>
            <EmptyState
              title="Nothing matches"
              action={
                s.q || s.category ? (
                  <Button onClick={() => set({ q: "", category: "" })}>Clear filters</Button>
                ) : null
              }
            >
              Try another search or category.
            </EmptyState>
          </Panel>
        }
      >
        {(data) => (
          <>
            <ul className="grid gap-3 sm:grid-cols-2 xl:grid-cols-3" aria-label="Listings">
              {data.items.map((l) => (
                <li
                  key={l.id}
                  className="flex min-w-0 flex-col gap-3 rounded-lg border border-line bg-surface p-4"
                >
                  <div className="flex items-start gap-2">
                    <div className="min-w-0 flex-1">
                      <h2 className="font-semibold">{l.name}</h2>
                      <p className="flex items-center gap-1 text-xs text-fg-2">
                        {l.publisher}
                        {l.verified ? (
                          <>
                            <BadgeCheck aria-hidden="true" className="size-3.5 text-accent-text" />
                            <span className="sr-only">(verified publisher)</span>
                          </>
                        ) : null}
                      </p>
                    </div>
                    <Chip>{l.category}</Chip>
                  </div>
                  <p className="line-clamp-3 text-[13px] text-fg-2">{l.summary}</p>
                  <div className="mt-auto flex flex-wrap items-center gap-x-3 gap-y-2 border-t border-line-soft pt-3 text-xs text-muted">
                    <span className="code">{l.version}</span>
                    <span>{formatCount(l.installs)} installs</span>
                    <span>updated {formatRelative(l.updated_at)}</span>
                    <span className="ml-auto">
                      {l.installed ? (
                        <span className="inline-flex items-center gap-2">
                          <StatusPill tone="ok">Installed</StatusPill>
                          <Link
                            to={`/registry/${l.agent_id}`}
                            className="text-accent-text hover:underline"
                          >
                            Open<span className="sr-only"> {l.name} in Registry</span>
                          </Link>
                        </span>
                      ) : canInstall ? (
                        <Button
                          size="sm"
                          icon={<Download aria-hidden="true" />}
                          onClick={() => setPending(l)}
                        >
                          Install<span className="sr-only"> {l.name}</span>
                        </Button>
                      ) : null}
                    </span>
                  </div>
                </li>
              ))}
            </ul>
            <Panel>
              <Pagination
                summary={`${data.items.length} listings on this page`}
                hasPrevious={hasPrevious}
                nextCursor={data.next_cursor}
                onPrevious={previous}
                onNext={next}
              />
            </Panel>
          </>
        )}
      </QueryView>
      <ConfirmDialog
        open={pending !== null}
        onOpenChange={(open) => !open && setPending(null)}
        title={`Install ${pending?.name ?? ""}?`}
        description="Adds the agent to your Registry in review. It can't be used in any channel until an admin approves it."
        confirmLabel="Install"
        busy={install.isPending}
        onConfirm={() =>
          pending &&
          install.mutate(pending.id, {
            onSuccess: (l) => {
              toast.success(`${l.name} installed. It's in your Registry, pending review.`);
              setPending(null);
            },
            onError: (e) => {
              toast.error(errorMessage(e));
              setPending(null);
            },
          })
        }
      />
    </PageFrame>
  );
}
