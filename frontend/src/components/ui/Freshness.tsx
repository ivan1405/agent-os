import type { Freshness } from "@/lib/api/types";
import { formatDateTime, formatRelative, timeZoneLabel } from "@/lib/format";
import { cn } from "./cn";

/** "Data as of 18 Dec 2026, 19:24 UTC · updated 3 minutes ago". */
export function FreshnessLine({
  freshness,
  timeZone = "UTC",
  extra,
  className,
}: {
  freshness: Freshness | null | undefined;
  timeZone?: string;
  extra?: string;
  className?: string;
}) {
  if (!freshness) return null;
  return (
    <p className={cn("flex items-center gap-2 text-[12.5px] text-fg-2", className)}>
      <span
        aria-hidden="true"
        className={cn(
          "size-[7px] shrink-0 rounded-full",
          freshness.partial ? "bg-warn-fg" : "bg-ok-fg",
        )}
      />
      <span>
        Data as of {formatDateTime(freshness.as_of, timeZone)} {timeZoneLabel(timeZone)} · updated{" "}
        {formatRelative(freshness.as_of)}
        {freshness.partial ? " · partial" : ""}
        {extra ? ` · ${extra}` : ""}
      </span>
    </p>
  );
}
