import { ArrowDownRight, ArrowUpRight, Minus } from "lucide-react";
import type { ReactNode } from "react";
import { cn } from "./cn";
import { Sparkline } from "./TimeSeriesChart";

export function StatGrid({
  children,
  label,
  className,
}: {
  children: ReactNode;
  label: string;
  className?: string;
}) {
  return (
    <section
      aria-label={label}
      className={cn("grid grid-cols-2 gap-3 sm:grid-cols-3 xl:grid-cols-5", className)}
    >
      {children}
    </section>
  );
}

export function Stat({
  label,
  value,
  unit,
  detail,
  info,
  className,
  delta,
  sparkline,
}: {
  label: ReactNode;
  value: ReactNode;
  unit?: ReactNode;
  detail?: ReactNode;
  info?: ReactNode;
  className?: string;
  delta?: { percent: number; label?: string; tone?: "neutral" | "positive" | "negative" };
  sparkline?: readonly number[];
}) {
  const Direction =
    delta && delta.percent !== 0 ? (delta.percent > 0 ? ArrowUpRight : ArrowDownRight) : Minus;
  return (
    <div
      className={cn("min-w-0 rounded-lg border border-line bg-surface p-4 shadow-card", className)}
    >
      <div className="flex items-center gap-1.5 text-xs font-medium text-fg-2">
        {label}
        {info}
      </div>
      <div className="mt-2 flex flex-wrap items-center justify-between gap-x-2 gap-y-1">
        <div className="flex max-w-full flex-wrap items-baseline gap-x-1 text-2xl font-semibold tracking-[-0.035em]">
          <span className="whitespace-nowrap tabular-nums">{value}</span>
          {unit ? (
            <small className="text-xs font-medium whitespace-nowrap text-muted">{unit}</small>
          ) : null}
        </div>
        {sparkline && sparkline.length > 1 ? (
          <Sparkline values={sparkline} className="hidden h-7 w-12 shrink-0 text-accent sm:block" />
        ) : null}
      </div>
      {delta ? (
        <div className="mt-2 flex flex-wrap items-center gap-1.5 text-xs text-muted">
          <span
            className={cn(
              "inline-flex items-center gap-0.5 rounded-sm bg-neutral-bg px-1 py-0.5 font-semibold tabular-nums",
              delta.tone === "positive" && "bg-ok-bg text-ok-fg",
              delta.tone === "negative" && "bg-bad-bg text-bad-fg",
            )}
          >
            <Direction aria-hidden="true" className="size-3" />
            {delta.percent > 0 ? "+" : ""}
            {new Intl.NumberFormat(undefined, {
              style: "percent",
              maximumFractionDigits: 1,
            }).format(delta.percent / 100)}
          </span>
          {delta.label ?? "vs. previous period"}
        </div>
      ) : null}
      {detail ? <div className="mt-1 text-xs text-muted">{detail}</div> : null}
    </div>
  );
}
