import { initials } from "@/lib/format";
import { cn } from "./cn";

export function Avatar({ name, className }: { name: string; className?: string }) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "inline-grid size-6 shrink-0 place-items-center rounded-full border border-line bg-neutral-bg text-[10.5px] font-semibold text-fg-2",
        className,
      )}
    >
      {initials(name)}
    </span>
  );
}

export function Person({ name, detail }: { name: string; detail?: string | null }) {
  return (
    <span className="flex min-w-0 items-center gap-2">
      <Avatar name={name} />
      <span className="min-w-0 leading-tight">
        <span className="block truncate">{name}</span>
        {detail ? <span className="block truncate text-xs text-muted">{detail}</span> : null}
      </span>
    </span>
  );
}
