import type { ReactNode } from "react";

export interface RankedBarItem {
  key: string;
  label: ReactNode;
  value: number;
  detail?: ReactNode;
}

export function RankedBars({
  label,
  items,
  formatValue,
}: {
  label: string;
  items: readonly RankedBarItem[];
  formatValue: (value: number) => string;
}) {
  const max = Math.max(0, ...items.map(({ value }) => value));
  return (
    <ol aria-label={label} className="space-y-3">
      {items.map((item, i) => (
        <li
          key={item.key}
          className="grid grid-cols-[1.2rem_minmax(0,1fr)_auto] items-center gap-x-2.5 gap-y-1.5"
        >
          <span aria-hidden="true" className="text-xs text-muted tabular-nums">
            {i + 1}
          </span>
          <span className="min-w-0 truncate font-medium">{item.label}</span>
          <span className="text-right text-sm tabular-nums">
            {formatValue(item.value)}
            {item.detail ? <span className="block text-xs text-muted">{item.detail}</span> : null}
          </span>
          <span
            aria-hidden="true"
            className="col-span-2 col-start-2 h-1 overflow-hidden rounded-full bg-neutral-bg"
          >
            <span
              className="block h-full rounded-full bg-accent"
              style={{ width: `${max > 0 ? (Math.max(0, item.value) / max) * 100 : 0}%` }}
            />
          </span>
        </li>
      ))}
    </ol>
  );
}
