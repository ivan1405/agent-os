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
import {
  GripVertical,
  MoveDiagonal,
  MoveDiagonal2,
  MoveVertical,
  SlidersHorizontal,
} from "lucide-react";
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
type Size = { cols: number; rows: number };
type Card = Size & { id: ChartId; tabletCols?: number };
type Resize = Size & { id: ChartId };
const COLUMN_COUNT = 12;
const GAP = 12;
const ROW_HEIGHT = 52;
const MIN_ROWS = 4;
const MAX_ROWS = 12;
const DEFAULT_ROWS = 5;
const PREVIOUS_WIDTH = { normal: 4, wide: 8, full: 12 } as const;
const DEFAULT = (Object.keys(TITLES) as ChartId[]).map((id): Card => ({
  id,
  cols: 4,
  rows: DEFAULT_ROWS,
}));

function isChartId(id: unknown): id is ChartId {
  return typeof id === "string" && Object.hasOwn(TITLES, id);
}

function inRange(value: unknown, min: number, max: number): value is number {
  return typeof value === "number" && Number.isInteger(value) && value >= min && value <= max;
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
      const cols = inRange(card.cols, 3, COLUMN_COUNT)
        ? card.cols
        : card.size && Object.hasOwn(PREVIOUS_WIDTH, card.size)
          ? PREVIOUS_WIDTH[card.size]
          : 4;
      cards.push({
        id: card.id,
        cols,
        tabletCols: inRange(card.tabletCols, 6, COLUMN_COUNT) ? card.tabletCols : undefined,
        rows: inRange(card.rows, MIN_ROWS, MAX_ROWS) ? card.rows : DEFAULT_ROWS,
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
  rows,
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
  rows: number;
  min: number;
  editing: boolean;
  step: number;
  helpId: string;
  resizing: boolean;
  onResize: (id: ChartId, size: Size) => void;
  onPreview: (resize: Resize | null) => void;
  onMove: (id: ChartId, direction: number) => void;
  children: ReactNode;
}) {
  const { listeners, setActivatorNodeRef, setNodeRef, isDragging, isOver, transform, transition } =
    useSortable({ id, disabled: !editing || resizing });
  const gesture = useRef<(Size & { x: number; y: number; direction: number; step: number }) | null>(
    null,
  );
  const clampCols = (value: number) => Math.max(min, Math.min(COLUMN_COUNT, value));
  const clampRows = (value: number) => Math.max(MIN_ROWS, Math.min(MAX_ROWS, value));

  function sizeAt(event: PointerEvent, drag: NonNullable<typeof gesture.current>): Size {
    return {
      cols: clampCols(
        drag.cols + Math.round(((event.clientX - drag.x) * drag.direction) / drag.step),
      ),
      rows: clampRows(drag.rows + Math.round((event.clientY - drag.y) / (ROW_HEIGHT + GAP))),
    };
  }

  function resizeGrip(direction: number) {
    const leading = direction < 0;
    const vertical = direction === 0;
    const title = vertical ? `Resize ${TITLES[id]} height` : `Resize ${TITLES[id]}`;
    const Icon = vertical ? MoveVertical : leading ? MoveDiagonal2 : MoveDiagonal;
    return (
      <button
        type="button"
        role={leading ? undefined : "slider"}
        aria-hidden={leading || undefined}
        tabIndex={leading ? -1 : undefined}
        aria-label={leading ? undefined : title}
        aria-describedby={leading ? undefined : helpId}
        aria-valuemin={leading ? undefined : vertical ? MIN_ROWS : min}
        aria-valuemax={leading ? undefined : vertical ? MAX_ROWS : COLUMN_COUNT}
        aria-valuenow={leading ? undefined : vertical ? rows : cols}
        aria-orientation={vertical ? "vertical" : undefined}
        aria-valuetext={leading ? undefined : vertical ? `${rows} rows` : `${cols} columns`}
        title={title}
        className={cn(
          "absolute bottom-1 z-10 grid size-8 touch-none place-items-center rounded-md border border-line bg-surface text-muted shadow-card hover:border-accent hover:text-accent focus-visible:text-accent",
          vertical
            ? "left-1/2 -translate-x-1/2 cursor-ns-resize"
            : leading
              ? "left-1 cursor-nesw-resize"
              : "right-1 cursor-nwse-resize",
        )}
        onPointerDown={(event) => {
          if (event.button !== 0 || !step) return;
          event.currentTarget.setPointerCapture(event.pointerId);
          gesture.current = { x: event.clientX, y: event.clientY, cols, rows, direction, step };
          onPreview({ id, cols, rows });
        }}
        onPointerMove={(event) => {
          if (gesture.current) onPreview({ id, ...sizeAt(event, gesture.current) });
        }}
        onPointerUp={(event) => {
          if (!gesture.current) return;
          const size = sizeAt(event, gesture.current);
          gesture.current = null;
          onPreview(null);
          onResize(id, size);
        }}
        onLostPointerCapture={() => {
          if (!gesture.current) return;
          gesture.current = null;
          onPreview(null);
        }}
        onKeyDown={(event) => {
          const height = vertical || event.shiftKey;
          const current = height ? rows : cols;
          const sizes: Record<string, number> = {
            ArrowLeft: current - 1,
            ArrowDown: current + (height ? 1 : -1),
            ArrowRight: current + 1,
            ArrowUp: current + (height ? -1 : 1),
            Home: height ? MIN_ROWS : min,
            End: height ? MAX_ROWS : COLUMN_COUNT,
          };
          const size = sizes[event.key];
          if (typeof size !== "number") return;
          event.preventDefault();
          onResize(id, height ? { cols, rows: clampRows(size) } : { cols: clampCols(size), rows });
        }}
      >
        <Icon aria-hidden="true" className="size-4" />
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
        gridRow: `span ${rows}`,
        transform: CSS.Translate.toString(transform),
        transition: transition ?? undefined,
      }}
    >
      <div
        className={cn(
          "h-full [&>section]:flex [&>section]:h-full [&>section]:flex-col [&>section>div:first-child]:shrink-0",
          editing && "[&>section>div:first-child]:pl-12 [&>section]:pb-10",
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
      {editing && !isDragging && resizeGrip(0)}
      {resizing && (
        <span
          aria-hidden="true"
          className="pointer-events-none absolute right-2 bottom-11 rounded-md bg-accent px-2 py-1 text-xs font-medium text-accent-fg"
        >
          {cols} cols × {rows} rows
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
  const step = (width + GAP) / COLUMN_COUNT;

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

  function resize(id: ChartId, { cols, rows }: Size) {
    save(
      cards.map((card) =>
        card.id !== id
          ? card
          : breakpoint === "tablet"
            ? { ...card, tabletCols: cols, rows }
            : breakpoint === "mobile"
              ? { ...card, rows }
              : { ...card, cols, rows },
      ),
    );
    setAnnouncement(`${TITLES[id]} is ${cols} columns wide and ${rows} rows tall.`);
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
            {breakpoint === "mobile"
              ? " Drag the bottom handle to change height."
              : " Drag a bottom corner to resize width and height."}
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
            className="grid min-w-0 grid-cols-12"
            style={{ gap: GAP, gridAutoRows: ROW_HEIGHT }}
          >
            {cards.map((card, index) => (
              <ChartCard
                key={card.id}
                id={card.id}
                cols={preview?.id === card.id ? preview.cols : cardWidth(card, breakpoint)}
                rows={preview?.id === card.id ? preview.rows : card.rows}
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
