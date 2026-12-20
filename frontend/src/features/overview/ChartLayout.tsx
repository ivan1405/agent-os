import { ArrowLeft, ArrowRight, GripVertical, SlidersHorizontal } from "lucide-react";
import { useState, type ReactNode } from "react";
import { Button } from "@/components/ui/Button";
import { cn } from "@/components/ui/cn";

const TITLES = {
  daily: "Daily spend",
  agents: "Most used agents",
  assistants: "AI assistants",
  teams: "Top teams",
  agentSpend: "Top agents by spend",
  models: "Top models",
} as const;

export type ChartId = keyof typeof TITLES;
type Size = "normal" | "wide" | "full";
type Card = { id: ChartId; size: Size };
type Layout = { row: boolean; cards: Card[] };
const DEFAULT: Layout = {
  row: false,
  cards: (Object.keys(TITLES) as ChartId[]).map((id) => ({ id, size: "normal" })),
};
const WIDTH: Record<Size, string> = {
  normal: "lg:col-span-4 sm:col-span-6",
  wide: "lg:col-span-8 sm:col-span-12",
  full: "sm:col-span-12",
};
const CHART_DRAG_TYPE = "application/x-agentos-overview-chart";

function readLayout(key: string): Layout {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? "null") as Partial<Layout> | null;
    if (!saved || !Array.isArray(saved.cards)) return DEFAULT;
    const cards: Card[] = [];
    for (const card of saved.cards) {
      if (card && Object.hasOwn(TITLES, card.id) && !cards.some(({ id }) => id === card.id))
        cards.push({ id: card.id, size: Object.hasOwn(WIDTH, card.size) ? card.size : "normal" });
    }
    return {
      row: saved.row === true,
      cards: [...cards, ...DEFAULT.cards.filter(({ id }) => !cards.some((card) => card.id === id))],
    };
  } catch {
    return DEFAULT;
  }
}

export function ChartLayout({
  storageKey,
  charts,
}: {
  storageKey: string;
  charts: Record<ChartId, ReactNode>;
}) {
  const [layout, setLayout] = useState(() => readLayout(storageKey));
  const [editing, setEditing] = useState(false);
  const [dragging, setDragging] = useState<ChartId | null>(null);
  const [announcement, setAnnouncement] = useState("");

  function update(next: Layout) {
    setLayout(next);
    try {
      if (next === DEFAULT) localStorage.removeItem(storageKey);
      else localStorage.setItem(storageKey, JSON.stringify(next));
    } catch {
      // Layout controls still work if storage is unavailable.
    }
  }

  function move(id: ChartId, index: number) {
    const cards = [...layout.cards];
    const from = cards.findIndex((card) => card.id === id);
    if (from === index || from < 0 || index < 0 || index >= cards.length) return;
    const [card] = cards.splice(from, 1);
    if (!card) return;
    cards.splice(index, 0, card);
    update({ ...layout, cards });
    setAnnouncement(`${TITLES[id]} moved to position ${index + 1} of ${cards.length}.`);
  }

  return (
    <section aria-label="Overview charts" className="grid min-w-0 gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">Spend & usage charts</h3>
        <Button
          size="sm"
          aria-pressed={editing}
          icon={<SlidersHorizontal />}
          onClick={() => setEditing(!editing)}
        >
          {editing ? "Done" : "Customize"}
        </Button>
      </div>
      {editing && (
        <div className="flex flex-wrap items-center gap-2 rounded-lg border border-line bg-surface p-3">
          <label className="inline-flex items-center gap-2 text-sm">
            Layout
            <select
              className="rounded-md border border-line bg-surface px-2 py-1"
              value={layout.row ? "row" : "grid"}
              onChange={(event) => update({ ...layout, row: event.target.value === "row" })}
            >
              <option value="grid">Responsive grid</option>
              <option value="row">All in one row</option>
            </select>
          </label>
          <span className="min-w-0 flex-1 text-xs text-muted">
            Drag a handle or use the arrows to reorder.
            {layout.row && " Single row uses equal widths."}
          </span>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              update(DEFAULT);
              setAnnouncement("Default chart layout restored.");
            }}
          >
            Reset layout
          </Button>
        </div>
      )}
      <span className="sr-only" role="status">
        {announcement}
      </span>
      <ul
        aria-label="Chart cards"
        // eslint-disable-next-line jsx-a11y/no-noninteractive-tabindex -- Keyboard users need to scroll the single row.
        tabIndex={layout.row ? 0 : undefined}
        className={cn(
          "items-start gap-3",
          layout.row
            ? "grid min-w-0 auto-cols-[minmax(265px,1fr)] grid-flow-col overflow-x-auto p-1 pb-3"
            : "grid grid-cols-1 sm:grid-cols-12",
        )}
      >
        {layout.cards.map(({ id, size }, index) => (
          <li
            key={id}
            aria-label={TITLES[id]}
            className={cn("min-w-0", !layout.row && WIDTH[size], dragging === id && "opacity-60")}
            onDragOver={
              editing
                ? (event) => {
                    if (event.dataTransfer.types.includes(CHART_DRAG_TYPE)) event.preventDefault();
                  }
                : undefined
            }
            onDrop={
              editing
                ? (event) => {
                    event.preventDefault();
                    const source = event.dataTransfer.getData(CHART_DRAG_TYPE);
                    if (Object.hasOwn(TITLES, source)) move(source as ChartId, index);
                    setDragging(null);
                  }
                : undefined
            }
          >
            {editing && (
              <div className="mb-1 flex flex-wrap items-center gap-1 rounded-md border border-line bg-surface px-2 py-1 text-fg">
                <span
                  draggable
                  title={`Drag ${TITLES[id]}`}
                  className="inline-flex cursor-grab p-1 text-muted active:cursor-grabbing"
                  onDragStart={(event) => {
                    event.dataTransfer.setData(CHART_DRAG_TYPE, id);
                    event.dataTransfer.effectAllowed = "move";
                    setDragging(id);
                  }}
                  onDragEnd={() => setDragging(null)}
                >
                  <GripVertical aria-hidden="true" className="pointer-events-none size-4" />
                </span>
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={`Move ${TITLES[id]} earlier`}
                  disabled={index === 0}
                  icon={<ArrowLeft />}
                  onClick={() => move(id, index - 1)}
                />
                <Button
                  size="sm"
                  variant="ghost"
                  aria-label={`Move ${TITLES[id]} later`}
                  disabled={index === layout.cards.length - 1}
                  icon={<ArrowRight />}
                  onClick={() => move(id, index + 1)}
                />
                <select
                  aria-label={`${TITLES[id]} size`}
                  value={size}
                  disabled={layout.row}
                  className="ml-auto rounded-md border border-line bg-surface px-2 py-1 text-xs disabled:opacity-55"
                  onChange={(event) => {
                    const size = event.target.value as Size;
                    update({
                      ...layout,
                      cards: layout.cards.map((card) => (card.id === id ? { id, size } : card)),
                    });
                  }}
                >
                  <option value="normal">Normal</option>
                  <option value="wide">Wide</option>
                  <option value="full">Full width</option>
                </select>
              </div>
            )}
            {charts[id]}
          </li>
        ))}
      </ul>
    </section>
  );
}
