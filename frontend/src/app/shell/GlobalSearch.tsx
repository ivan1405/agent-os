import { useQuery } from "@tanstack/react-query";
import { Command } from "cmdk";
import { Bot, CornerDownLeft, Search } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate } from "react-router";
import { Kbd } from "@/components/ui/Badge";
import { api } from "@/lib/api/client";
import type { Page } from "@/lib/api/types";
import { useTenantKey } from "@/lib/api/queryKeys";
import { useDebounced } from "@/lib/hooks/useDebounced";
import { useModuleState } from "@/lib/capabilities/CapabilitiesProvider";
import type { FeatureModule } from "../featureModule";
import { navIcon } from "./icons";
import { useNavModel } from "./useNavModel";

interface AgentHit {
  id: string;
  name: string;
  kind: "native" | "external" | "partner";
  description: string;
}

const isMac = typeof navigator !== "undefined" && /Mac|iPhone|iPad/.test(navigator.platform);
export const SEARCH_SHORTCUT = isMac ? "⌘K" : "Ctrl K";

/** Search box in the top bar; Ctrl/⌘+K or "/" opens it from anywhere. */
export function GlobalSearch({ modules }: { modules: readonly FeatureModule[] }) {
  const [open, setOpen] = useState(false);
  const [term, setTerm] = useState("");
  const navigate = useNavigate();
  const { groups } = useNavModel(modules);
  const registry = useModuleState("registry");
  const key = useTenantKey();
  const debounced = useDebounced(term.trim(), 200);

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const typing = target?.closest("input, textarea, select, [contenteditable=true]");
      if (
        (event.key === "k" && (event.metaKey || event.ctrlKey)) ||
        (event.key === "/" && !typing)
      ) {
        event.preventDefault();
        setOpen(true);
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const agents = useQuery({
    queryKey: key("registry", "search", debounced),
    queryFn: ({ signal }) =>
      api<Page<AgentHit>>("/api/v1/registry/agents", { query: { q: debounced, limit: 6 }, signal }),
    enabled: open && registry === "available" && debounced.length >= 2,
    staleTime: 10_000,
  });

  const go = (path: string) => {
    setOpen(false);
    setTerm("");
    navigate(path);
  };

  return (
    <>
      <button
        type="button"
        onClick={() => setOpen(true)}
        aria-label="Search agents and pages"
        aria-keyshortcuts={isMac ? "Meta+K" : "Control+K"}
        className="flex h-9 w-full max-w-[280px] min-w-0 items-center gap-2 rounded-md border border-line bg-bg px-2.5 text-sm text-muted transition-colors hover:border-fg-2/30 hover:text-fg"
      >
        <Search aria-hidden="true" className="size-[15px] shrink-0" />
        <span className="min-w-0 flex-1 truncate text-left">Search agents and pages</span>
        <span className="hidden sm:inline">
          <Kbd>{SEARCH_SHORTCUT}</Kbd>
        </span>
      </button>
      <Command.Dialog
        open={open}
        onOpenChange={setOpen}
        label="Search agents and pages"
        overlayClassName="fixed inset-0 z-40 bg-overlay"
        contentClassName="fixed top-[12vh] left-1/2 z-50 w-[min(600px,calc(100vw-24px))] -translate-x-1/2 overflow-hidden rounded-lg border border-line bg-surface shadow-pop"
      >
        <div className="flex items-center gap-2 border-b border-line px-3.5">
          <Search aria-hidden="true" className="size-4 text-muted" />
          <Command.Input
            value={term}
            onValueChange={setTerm}
            placeholder="Search agents and pages"
            className="h-12 min-w-0 flex-1 bg-transparent text-[15px] text-fg outline-none placeholder:text-muted"
          />
          <Kbd>Esc</Kbd>
        </div>
        <Command.List className="max-h-[min(420px,60vh)] overflow-y-auto p-1.5">
          <Command.Empty className="px-3 py-6 text-center text-sm text-muted">
            {agents.isFetching ? "Searching…" : "No matches."}
          </Command.Empty>
          {agents.data?.items.length ? (
            <Command.Group heading="Agents" className={groupClass}>
              {agents.data.items.map((agent) => (
                <Command.Item
                  key={agent.id}
                  value={`agent ${agent.name} ${agent.description} ${agent.id}`}
                  onSelect={() => go(`/registry/${agent.id}`)}
                  className={itemClass}
                >
                  <Bot aria-hidden="true" className="size-4 text-fg-2" />
                  <span className="min-w-0 flex-1 truncate">
                    {agent.name}
                    <span className="ml-2 text-xs text-muted">
                      {agent.kind === "native" ? "Native" : "External"}
                    </span>
                  </span>
                  <CornerDownLeft
                    aria-hidden="true"
                    className="hidden size-3.5 text-muted group-data-[selected=true]:block"
                  />
                </Command.Item>
              ))}
            </Command.Group>
          ) : null}
          {groups.map(({ group, items }) => (
            <Command.Group key={group} heading={group} className={groupClass}>
              {items.map((item) => {
                const Icon = navIcon(item.icon);
                return (
                  <Command.Item
                    key={item.path}
                    value={`page ${item.label} ${group}`}
                    onSelect={() => go(item.path)}
                    className={itemClass}
                  >
                    <Icon aria-hidden="true" className="size-4 text-fg-2" />
                    <span className="flex-1">{item.label}</span>
                    <CornerDownLeft
                      aria-hidden="true"
                      className="hidden size-3.5 text-muted group-data-[selected=true]:block"
                    />
                  </Command.Item>
                );
              })}
            </Command.Group>
          ))}
        </Command.List>
      </Command.Dialog>
    </>
  );
}

const groupClass =
  "[&_[cmdk-group-heading]]:px-2.5 [&_[cmdk-group-heading]]:pt-2 [&_[cmdk-group-heading]]:pb-1 [&_[cmdk-group-heading]]:text-2xs [&_[cmdk-group-heading]]:font-semibold [&_[cmdk-group-heading]]:tracking-wider [&_[cmdk-group-heading]]:text-muted [&_[cmdk-group-heading]]:uppercase";
const itemClass =
  "group flex cursor-default items-center gap-2.5 rounded-md px-2.5 py-2 text-sm data-[selected=true]:bg-surface-2";
