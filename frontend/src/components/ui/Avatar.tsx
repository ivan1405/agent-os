import { initials } from "@/lib/format";
import { cn } from "./cn";

const AVATAR_TONES = {
  neutral: "border-line bg-neutral-bg text-fg-2",
  accent: "border-line bg-accent-soft text-accent-text",
  nav: "border-nav-line bg-nav-active-bg text-nav-active-fg",
};

export function Avatar({
  name,
  className,
  tone = "neutral",
}: {
  name: string;
  className?: string;
  tone?: keyof typeof AVATAR_TONES;
}) {
  return (
    <span
      aria-hidden="true"
      className={cn(
        "inline-grid size-7 shrink-0 place-items-center rounded-full border text-2xs font-semibold",
        AVATAR_TONES[tone],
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
