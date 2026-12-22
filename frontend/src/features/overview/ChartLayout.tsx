import {
  DndContext,
  DragOverlay,
  pointerWithin,
  PointerSensor,
  useSensor,
  useSensors,
} from "@dnd-kit/core";
import { arrayMove, rectSortingStrategy, SortableContext, useSortable } from "@dnd-kit/sortable";
import { CSS } from "@dnd-kit/utilities";
import { GripVertical, MoveHorizontal, SlidersHorizontal } from "lucide-react";
import { useEffect, useId, useRef, useState, type PointerEvent, type ReactNode } from "react";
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

type ChartId = keyof typeof TITLES;
type Breakpoint = "desktop" | "tablet" | "mobile";
type Card = { id: ChartId; cols: number; tabletCols?: number };
type Resize = { id: ChartId; cols: number };
const COLUMN_COUNT = 12;
const PREVIOUS_WIDTH = { normal: 4, wide: 8, full: 12 } as const;
const DEFAULT = (Object.keys(TITLES) as ChartId[]).map((id): Card => ({ id, cols: 4 }));

function isChartId(id: unknown): id is ChartId {
  return typeof id === "string" && Object.hasOwn(TITLES, id);
}

function isWidth(value: unknown, min: number): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= min && value <= 12;
}

function readLayout(key: string): Card[] {
  try {
    const saved = JSON.parse(localStorage.getItem(key) ?? "null") as {
      cards?: (Partial<Card> & { size?: keyof typeof PREVIOUS_WIDTH })[];
    } | null;
    if (!Array.isArray(saved?.cards)) return DEFAULT;
    const cards: Card[] = [];
    for (const card of saved.cards) {
      if (!isChartId(card?.id) || cards.some(({ id }) => id === card.id)) continue;
      const cols = isWidth(card.cols, 3)
        ? card.cols
        : card.size && Object.hasOwn(PREVIOUS_WIDTH, card.size)
          ? PREVIOUS_WIDTH[card.size]
          : 4;
      cards.push({
        id: card.id,
        cols,
        tabletCols: isWidth(card.tabletCols, 6) ? card.tabletCols : undefined,
      });
    }
    return [...cards, ...DEFAULT.filter(({ id }) => !cards.some((card) => card.id === id))];
  } catch {
    return DEFAULT;
  }
}

function cardWidth(card: Card, breakpoint: Breakpoint) {
  if (breakpoint === "mobile") return COLUMN_COUNT;
  if (breakpoint === "tablet") return card.tabletCols ?? (card.cols > 6 ? 12 : 6);
  return card.cols;
}

function ChartCard({
  id,
  cols,
  min,
  editing,
  step,
  helpId,
  resizing,
  onResize,
  onPreview,
  onMove,
  children,
}: {
  id: ChartId;
  cols: number;
  min: number;
  editing: boolean;
  step: number;
  helpId: string;
  resizing: boolean;
  onResize: (id: ChartId, cols: number) => void;
  onPreview: (resize: Resize | null) => void;
  onMove: (id: ChartId, direction: number) => void;
  children: ReactNode;
}) {
  const { listeners, setActivatorNodeRef, setNodeRef, isDragging, isOver, transform, transition } =
    useSortable({ id, disabled: !editing || resizing });
  const gesture = useRef<{ start: number; cols: number; direction: number; step: number } | null>(
    null,
  );
  const clamp = (value: number) => Math.max(min, Math.min(COLUMN_COUNT, value));
  function widthAt(event: PointerEvent) {
    const drag = gesture.current;
    return drag
      ? clamp(drag.cols + Math.round(((event.clientX - drag.start) * drag.direction) / drag.step))
      : cols;
  }

  function resizeGrip(direction: number) {
    const leading = direction < 0;
    return (
      <button
        type="button"
        role={leading ? undefined : "slider"}
        aria-hidden={leading || undefined}
        tabIndex={leading ? -1 : undefined}
        aria-label={leading ? undefined : `Resize ${TITLES[id]}`}
        aria-describedby={leading ? undefined : helpId}
        aria-valuemin={leading ? undefined : min}
        aria-valuemax={leading ? undefined : COLUMN_COUNT}
        aria-valuenow={leading ? undefined : cols}
        aria-valuetext={leading ? undefined : `${cols} of ${COLUMN_COUNT} columns`}
        title={`Resize ${TITLES[id]}`}
        className={cn(
          "absolute bottom-1 z-10 grid size-8 touch-none cursor-ew-resize place-items-center rounded-md border border-line bg-surface text-muted shadow-card hover:border-accent hover:text-accent focus-visible:text-accent",
          leading ? "left-1" : "right-1",
        )}
        onPointerDown={(event) => {
          if (event.button !== 0 || !step) return;
          event.currentTarget.setPointerCapture(event.pointerId);
          gesture.current = { start: event.clientX, cols, direction, step };
          onPreview({ id, cols });
        }}
        onPointerMove={(event) => {
          if (gesture.current) onPreview({ id, cols: widthAt(event) });
        }}
        onPointerUp={(event) => {
          if (!gesture.current) return;
          const width = widthAt(event);
          gesture.current = null;
          onPreview(null);
          if (width !== cols || resizing) onResize(id, width);
        }}
        onLostPointerCapture={() => {
          if (!gesture.current) return;
          gesture.current = null;
          onPreview(null);
        }}
        onKeyDown={(event) => {
          const widths: Record<string, number> = {
            ArrowLeft: cols - 1,
            ArrowDown: cols - 1,
            ArrowRight: cols + 1,
            ArrowUp: cols + 1,
            Home: min,
            End: COLUMN_COUNT,
          };
          const width = widths[event.key];
          if (typeof width !== "number") return;
          event.preventDefault();
          onResize(id, clamp(width));
        }}
      >
        <MoveHorizontal aria-hidden="true" className="size-4" />
      </button>
    );
  }

  return (
    <li
      ref={setNodeRef}
      aria-label={TITLES[id]}
      data-drop-target={editing && isOver && !isDragging ? "" : undefined}
      data-resizing={resizing ? "" : undefined}
      className={cn(
        "@container/chart relative min-w-0 rounded-lg",
        isDragging && "border border-dashed border-accent bg-surface-2",
        editing && isOver && !isDragging && "ring-2 ring-accent",
        resizing && "ring-2 ring-accent",
      )}
      style={{
        gridColumn: `span ${cols}`,
        transform: CSS.Translate.toString(transform),
        transition: transition ?? undefined,
      }}
    >
      <div
        className={cn(
          editing && "[&>section>div:first-child]:pl-12",
          editing && min < COLUMN_COUNT && "[&>section]:pb-9",
          isDragging && "invisible",
        )}
      >
        {children}
      </div>
      {editing && (
        <button
          {...listeners}
          ref={setActivatorNodeRef}
          type="button"
          aria-label={`Move ${TITLES[id]}`}
          aria-describedby={helpId}
          title={`Move ${TITLES[id]}`}
          className="absolute top-2 left-2 z-10 grid size-8 touch-none cursor-grab place-items-center rounded-md border border-line bg-surface text-muted hover:border-accent hover:text-accent active:cursor-grabbing"
          onKeyDown={(event) => {
            if (!["ArrowLeft", "ArrowRight", "ArrowUp", "ArrowDown"].includes(event.key)) return;
            event.preventDefault();
            onMove(id, event.key === "ArrowLeft" || event.key === "ArrowUp" ? -1 : 1);
          }}
        >
          <GripVertical aria-hidden="true" className="size-4" />
        </button>
      )}
      {editing && min < COLUMN_COUNT && !isDragging && (
        <>
          {resizeGrip(-1)}
          {resizeGrip(1)}
        </>
      )}
      {resizing && (
        <span
          aria-hidden="true"
          className="pointer-events-none absolute bottom-1.5 left-1/2 -translate-x-1/2 rounded-md bg-accent px-2 py-1 text-xs font-medium text-accent-fg"
        >
          {cols} / {COLUMN_COUNT} columns
        </span>
      )}
    </li>
  );
}

export function ChartLayout({
  storageKey,
  charts,
}: {
  storageKey: string;
  charts: Record<ChartId, ReactNode>;
}) {
  const [cards, setCards] = useState(() => readLayout(storageKey));
  const [editing, setEditing] = useState(false);
  const [active, setActive] = useState<ChartId | null>(null);
  const [preview, setPreview] = useState<Resize | null>(null);
  const [announcement, setAnnouncement] = useState("");
  const [width, setWidth] = useState(0);
  const grid = useRef<HTMLUListElement>(null);
  const helpId = useId();
  const sensors = useSensors(useSensor(PointerSensor, { activationConstraint: { distance: 6 } }));
  const breakpoint: Breakpoint = width >= 960 ? "desktop" : width >= 560 ? "tablet" : "mobile";
  const min = breakpoint === "desktop" ? 3 : breakpoint === "tablet" ? 6 : COLUMN_COUNT;
  const gap = 12;
  const step = (width + gap) / COLUMN_COUNT;

  useEffect(() => {
    const node = grid.current;
    if (!node) return;
    setWidth(node.getBoundingClientRect().width);
    const observer = new ResizeObserver(([entry]) => {
      if (entry) setWidth(entry.contentRect.width);
    });
    observer.observe(node);
    return () => observer.disconnect();
  }, []);

  function save(next: Card[]) {
    setCards(next);
    try {
      if (next === DEFAULT) localStorage.removeItem(storageKey);
      else localStorage.setItem(storageKey, JSON.stringify({ cards: next }));
    } catch {
      // Layout controls still work if storage is unavailable.
    }
  }

  function move(id: ChartId, target: number) {
    const from = cards.findIndex((card) => card.id === id);
    if (from === target || target < 0 || target >= cards.length) return;
    save(arrayMove(cards, from, target));
    setAnnouncement(`${TITLES[id]} moved to position ${target + 1} of ${cards.length}.`);
  }

  function resize(id: ChartId, cols: number) {
    save(
      cards.map((card) =>
        card.id !== id
          ? card
          : breakpoint === "tablet"
            ? { ...card, tabletCols: cols }
            : { ...card, cols },
      ),
    );
    setAnnouncement(`${TITLES[id]} is ${cols} of ${COLUMN_COUNT} columns wide.`);
  }

  return (
    <section aria-label="Overview charts" className="grid min-w-0 gap-3">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <h3 className="text-sm font-semibold">Spend & usage charts</h3>
        <Button
          size="sm"
          variant={editing ? "primary" : "secondary"}
          aria-pressed={editing}
          icon={<SlidersHorizontal />}
          onClick={() => setEditing(!editing)}
        >
          {editing ? "Done" : "Customize"}
        </Button>
      </div>
      {editing && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-line bg-surface px-3 py-2">
          <p id={helpId} className="text-sm text-muted">
            Drag the grip in a card’s header to move it.
            {breakpoint !== "mobile" && " Drag a bottom corner to resize."}
            <span className="sr-only"> Use the arrow keys on a handle to move or resize.</span>
          </p>
          <Button
            size="sm"
            variant="ghost"
            onClick={() => {
              save(DEFAULT);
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
      <DndContext
        sensors={sensors}
        collisionDetection={pointerWithin}
        onDragStart={({ active }) => {
          if (isChartId(active.id)) setActive(active.id);
        }}
        onDragCancel={() => setActive(null)}
        onDragEnd={({ active, over }) => {
          setActive(null);
          if (over && isChartId(active.id))
            move(
              active.id,
              cards.findIndex(({ id }) => id === over.id),
            );
        }}
      >
        <SortableContext items={cards.map(({ id }) => id)} strategy={rectSortingStrategy}>
          <ul
            ref={grid}
            aria-label="Chart cards"
            className="grid min-w-0 grid-cols-12 items-start"
            style={{ gap }}
          >
            {cards.map((card, index) => (
              <ChartCard
                key={card.id}
                id={card.id}
                cols={preview?.id === card.id ? preview.cols : cardWidth(card, breakpoint)}
                min={min}
                editing={editing}
                step={step}
                helpId={helpId}
                resizing={preview?.id === card.id}
                onResize={resize}
                onPreview={setPreview}
                onMove={(id, direction) => move(id, index + direction)}
              >
                {charts[card.id]}
              </ChartCard>
            ))}
          </ul>
        </SortableContext>
        <DragOverlay dropAnimation={null}>
          {active && (
            <div
              aria-hidden="true"
              className="pointer-events-none flex items-center gap-2 rounded-lg border border-accent bg-surface px-3 py-3 text-sm font-semibold shadow-pop"
            >
              <GripVertical className="size-4 text-accent" />
              {TITLES[active]}
            </div>
          )}
        </DragOverlay>
      </DndContext>
    </section>
  );
}
