import { cn } from "./cn";

export function ProgressBar({
  value,
  max,
  label,
  hot,
  className,
}: {
  value: number;
  max: number;
  label: string;
  hot?: boolean;
  className?: string;
}) {
  const pct = max > 0 ? Math.min(100, Math.max(0, (value / max) * 100)) : 0;
  return (
    <div
      role="progressbar"
      aria-label={label}
      aria-valuemin={0}
      aria-valuemax={max}
      aria-valuenow={Math.min(value, max)}
      className={cn(
        "h-1.5 overflow-hidden rounded-full border border-line-soft bg-neutral-bg",
        className,
      )}
    >
      <span
        className={cn("block h-full", hot ? "bg-accent" : "bg-series-2")}
        style={{ width: `${pct}%` }}
      />
    </div>
  );
}
