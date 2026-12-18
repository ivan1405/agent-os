import { useId, useMemo } from "react";
import { cn } from "./cn";

export interface ChartSeries {
  key: string;
  label: string;
}

export interface ChartBucket {
  key: string;
  label: string;
  /** Numeric values for geometry only; display strings come from `format`. */
  values: Record<string, number>;
  total: number;
}

const seriesClass = ["fill-series-1", "fill-series-2", "fill-series-3"];
const swatchClass = ["bg-series-1", "bg-series-2", "bg-series-3"];

function niceMax(value: number): number {
  if (value <= 0) return 1;
  const exp = 10 ** Math.floor(Math.log10(value));
  const step = [1, 2, 2.5, 5, 10].find((s) => s * exp >= value) ?? 10;
  return step * exp;
}

/**
 * Stacked bar chart drawn from API data. Every bar is a button that drills into the records behind
 * it, and the same numbers are available as a table for screen readers.
 */
export function StackedBarChart({
  series,
  buckets,
  format,
  onSelect,
  selected,
  label,
  hiddenSeries = [],
  onToggleSeries,
}: {
  series: ChartSeries[];
  buckets: ChartBucket[];
  format: (value: number) => string;
  onSelect?: (bucket: ChartBucket) => void;
  selected?: string | null;
  label: string;
  hiddenSeries?: string[];
  onToggleSeries?: (key: string) => void;
}) {
  const titleId = useId();
  const visible = series.filter((s) => !hiddenSeries.includes(s.key));
  const max = useMemo(
    () =>
      niceMax(
        Math.max(
          0,
          ...buckets.map((b) => visible.reduce((sum, s) => sum + (b.values[s.key] ?? 0), 0)),
        ),
      ),
    [buckets, visible],
  );
  const height = 220;
  const ticks = [0, 0.5, 1].map((f) => f * max);
  const labelEvery = Math.max(1, Math.ceil(buckets.length / 6));

  return (
    <figure aria-labelledby={titleId} className="flex flex-col gap-3">
      <figcaption id={titleId} className="sr-only">
        {label}
      </figcaption>
      <div className="flex flex-wrap gap-3.5 text-xs text-fg-2">
        {series.map((s, i) => {
          const hidden = hiddenSeries.includes(s.key);
          return (
            <button
              key={s.key}
              type="button"
              aria-pressed={!hidden}
              onClick={() => onToggleSeries?.(s.key)}
              disabled={!onToggleSeries}
              className={cn(
                "flex items-center gap-1.5 rounded-sm",
                hidden && "opacity-50 line-through",
              )}
            >
              <span
                aria-hidden="true"
                className={cn("inline-block size-2.5 rounded-[2px]", swatchClass[i % 3])}
              />
              {s.label}
            </button>
          );
        })}
      </div>
      <div className="flex gap-2">
        <div
          aria-hidden="true"
          className="relative w-11 shrink-0 text-right text-[10.5px] text-muted"
          style={{ height }}
        >
          {ticks.map((tick) => (
            <span
              key={tick}
              className="absolute right-0 -translate-y-1/2"
              style={{ top: height - (tick / max) * height }}
            >
              {format(tick)}
            </span>
          ))}
        </div>
        <div className="min-w-0 flex-1">
          <div
            className="relative flex items-end gap-[3px] border-b border-line"
            style={{ height }}
          >
            {ticks.slice(1).map((tick) => (
              <span
                key={tick}
                aria-hidden="true"
                className="absolute inset-x-0 border-t border-grid"
                style={{ top: height - (tick / max) * height }}
              />
            ))}
            {buckets.map((bucket) => {
              const total = visible.reduce((sum, s) => sum + (bucket.values[s.key] ?? 0), 0);
              const isSelected = selected === bucket.key;
              return (
                <button
                  key={bucket.key}
                  type="button"
                  aria-label={`${bucket.label}: ${format(total)}. Show records`}
                  aria-pressed={isSelected}
                  onClick={() => onSelect?.(bucket)}
                  disabled={!onSelect}
                  className={cn(
                    "relative z-10 flex h-full min-w-[4px] flex-1 flex-col-reverse rounded-t-[2px] hover:opacity-85",
                    selected && !isSelected && "opacity-45",
                  )}
                >
                  <svg
                    aria-hidden="true"
                    className="w-full overflow-visible"
                    style={{ height: `${(total / max) * 100}%` }}
                  >
                    {(() => {
                      let offset = 0;
                      return visible.map((s) => {
                        const v = bucket.values[s.key] ?? 0;
                        const h = total > 0 ? (v / total) * 100 : 0;
                        const y = 100 - offset - h;
                        offset += h;
                        return (
                          <rect
                            key={s.key}
                            x="0"
                            y={`${y}%`}
                            width="100%"
                            height={`${h}%`}
                            className={seriesClass[series.indexOf(s) % 3]}
                          />
                        );
                      });
                    })()}
                  </svg>
                </button>
              );
            })}
          </div>
          <div aria-hidden="true" className="mt-1.5 flex gap-[3px] text-[10.5px] text-muted">
            {buckets.map((bucket, i) => (
              <span
                key={bucket.key}
                className="min-w-[4px] flex-1 overflow-visible whitespace-nowrap"
              >
                {i % labelEvery === 0 ? bucket.label : ""}
              </span>
            ))}
          </div>
        </div>
      </div>
      <details className="text-xs text-fg-2">
        <summary className="cursor-pointer select-none">View chart data as a table</summary>
        <div className="mt-2 max-h-64 overflow-auto">
          <table className="w-full text-left">
            <thead>
              <tr>
                <th scope="col" className="py-1 pr-3 font-medium">
                  Day
                </th>
                {series.map((s) => (
                  <th key={s.key} scope="col" className="py-1 pr-3 text-right font-medium">
                    {s.label}
                  </th>
                ))}
                <th scope="col" className="py-1 text-right font-medium">
                  Total
                </th>
              </tr>
            </thead>
            <tbody>
              {buckets.map((bucket) => (
                <tr key={bucket.key} className="border-t border-line-soft">
                  <th scope="row" className="py-1 pr-3 font-normal">
                    {bucket.label}
                  </th>
                  {series.map((s) => (
                    <td key={s.key} className="num py-1 pr-3 text-right">
                      {format(bucket.values[s.key] ?? 0)}
                    </td>
                  ))}
                  <td className="num py-1 text-right">{format(bucket.total)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
