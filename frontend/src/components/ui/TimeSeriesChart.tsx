import { useState } from "react";
import { cn } from "./cn";

export interface TimeSeriesPoint {
  label: string;
  values: Readonly<Record<string, number>>;
}

export interface TimeSeriesSeries {
  key: string;
  label: string;
  color: string;
}

export function Sparkline({
  values,
  className,
}: {
  values: readonly number[];
  className?: string;
}) {
  const low = Math.min(...values);
  const span = Math.max(...values) - low || 1;
  const points = values.map((v, i) =>
    [2 + (i / Math.max(1, values.length - 1)) * 60, 23 - ((v - low) / span) * 20].join(","),
  );
  return (
    <svg viewBox="0 0 64 26" className={className} aria-hidden="true">
      <polyline
        points={points.join(" ")}
        fill="none"
        stroke="currentColor"
        strokeWidth="1.6"
        strokeLinejoin="round"
      />
    </svg>
  );
}

export function TimeSeriesChart({
  label,
  points,
  series,
  formatValue,
  formatAxis = formatValue,
  variant = "area",
  fillHeight = false,
}: {
  label: string;
  points: readonly TimeSeriesPoint[];
  series: readonly TimeSeriesSeries[];
  formatValue: (value: number) => string;
  formatAxis?: (value: number) => string;
  variant?: "line" | "area" | "stacked";
  fillHeight?: boolean;
}) {
  const [current, setCurrent] = useState<number | null>(null);
  const point = current === null ? undefined : points[current];
  if (!points.length || !series.length) return null;
  const n = points.length;
  const width = 800;
  const height = 216;
  const x = (i: number) => (n === 1 ? width / 2 : (i / (n - 1)) * width);
  const values = points.map(({ values }) => series.map(({ key }) => values[key] ?? 0));
  const levels = values.map((row) =>
    variant === "stacked" ? row.map((_, i) => row.slice(0, i + 1).reduce((a, b) => a + b, 0)) : row,
  );
  const low = Math.min(0, ...levels.flat());
  const high = Math.max(0, ...levels.flat()) || (low === 0 ? 1 : 0);
  const span = high - low || 1;
  const y = (value: number) => height - 4 - ((value - low) / span) * (height - 8);
  const path = (data: number[]) => data.map((value, i) => `${x(i)},${y(value)}`);
  const ticks = [0, 0.25, 0.5, 0.75, 1];
  return (
    <figure aria-label={label} className={cn("space-y-3", fillHeight && "flex h-full flex-col")}>
      <div className={cn("flex gap-3", fillHeight && "min-h-28 flex-1")}>
        <div
          aria-hidden="true"
          className="flex flex-col justify-between py-0.5 text-right text-2xs text-muted tabular-nums"
        >
          {ticks.map((t) => (
            <span key={t}>{formatAxis(high - t * (high - low))}</span>
          ))}
        </div>
        <div className={cn("min-w-0 flex-1", fillHeight && "flex flex-col")}>
          <div className={cn("relative", fillHeight && "min-h-20 flex-1")}>
            <svg
              viewBox={`0 0 ${width} ${height}`}
              preserveAspectRatio="none"
              aria-hidden="true"
              className={cn(
                "w-full overflow-visible",
                fillHeight ? "absolute h-full" : "h-48 sm:h-56",
              )}
            >
              {ticks.map((t) => (
                <line
                  key={t}
                  x1={0}
                  x2={width}
                  y1={4 + t * (height - 8)}
                  y2={4 + t * (height - 8)}
                  stroke="var(--line)"
                  vectorEffect="non-scaling-stroke"
                />
              ))}
              {series.map(({ key, color }, j) => {
                const top = path(levels.map((row) => row[j] ?? 0));
                const bottom = path(
                  levels.map((row) => (variant === "stacked" && j > 0 ? (row[j - 1] ?? 0) : 0)),
                ).reverse();
                return (
                  <g key={key}>
                    {variant !== "line" && (
                      <polygon
                        points={[...top, ...bottom].join(" ")}
                        fill={color}
                        fillOpacity={variant === "stacked" ? 0.24 : 0.13}
                      />
                    )}
                    <polyline
                      points={top.join(" ")}
                      fill="none"
                      stroke={color}
                      strokeWidth="2"
                      vectorEffect="non-scaling-stroke"
                      strokeLinejoin="round"
                    />
                    {n === 1 ? (
                      <circle cx={x(0)} cy={y(levels[0]?.[j] ?? 0)} r="3" fill={color} />
                    ) : null}
                  </g>
                );
              })}
              {current !== null && point && (
                <line
                  x1={x(current)}
                  x2={x(current)}
                  y1={4}
                  y2={height - 4}
                  stroke="var(--muted)"
                  strokeDasharray="4 4"
                  vectorEffect="non-scaling-stroke"
                />
              )}
            </svg>
            <div
              className="absolute inset-0 cursor-crosshair"
              onPointerMove={(e) => {
                const rect = e.currentTarget.getBoundingClientRect();
                setCurrent(
                  Math.min(
                    n - 1,
                    Math.max(0, Math.round(((e.clientX - rect.left) / rect.width) * (n - 1))),
                  ),
                );
              }}
              onPointerLeave={() => setCurrent(null)}
            />
            {point && (
              <div
                aria-hidden="true"
                className={`pointer-events-none absolute top-1 z-10 rounded-md border border-line bg-surface px-3 py-2 text-xs shadow-pop ${(current ?? 0) > (n - 1) / 2 ? "left-2" : "right-2"}`}
              >
                <div className="mb-1 font-semibold">{point.label}</div>
                {series.map((s) => (
                  <div key={s.key} className="flex justify-between gap-4">
                    <span className="text-muted">{s.label}</span>
                    <span className="tabular-nums">{formatValue(point.values[s.key] ?? 0)}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
          <div aria-hidden="true" className="mt-2 flex justify-between gap-1 text-2xs text-muted">
            {[...new Set([0, Math.round((n - 1) / 2), n - 1])].map((i) => (
              <span key={i}>{points[i]?.label}</span>
            ))}
          </div>
        </div>
      </div>
      <figcaption className="flex flex-wrap items-center gap-x-4 gap-y-2 text-xs text-fg-2">
        {series.map((s) => (
          <span key={s.key} className="inline-flex items-center gap-1.5">
            <span
              aria-hidden="true"
              className="size-2 rounded-full"
              style={{ background: s.color }}
            />
            {s.label}
          </span>
        ))}
      </figcaption>
      <details className="text-xs text-muted">
        <summary className="w-fit cursor-pointer">View data</summary>
        <div className="mt-2 max-h-52 overflow-auto">
          <table className="w-full text-left">
            <thead>
              <tr>
                <th scope="col">Period</th>
                {series.map((s) => (
                  <th key={s.key} scope="col">
                    {s.label}
                  </th>
                ))}
              </tr>
            </thead>
            <tbody>
              {points.map((p, i) => (
                <tr key={i}>
                  <th scope="row">{p.label}</th>
                  {series.map((s) => (
                    <td key={s.key}>{formatValue(p.values[s.key] ?? 0)}</td>
                  ))}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </details>
    </figure>
  );
}
