import type { ReactNode } from "react";
import { cn } from "./cn";

export type Tone = "ok" | "warn" | "bad" | "neutral" | "accent";

const tones: Record<Tone, string> = {
  ok: "text-ok-fg bg-ok-bg border-ok-line",
  warn: "text-warn-fg bg-warn-bg border-warn-line",
  bad: "text-bad-fg bg-bad-bg border-bad-line",
  neutral: "text-neutral-fg bg-neutral-bg border-neutral-line",
  accent: "text-accent-text bg-accent-soft border-accent",
};

/** Status with a dot; the text carries the meaning, colour only reinforces it. */
export function StatusPill({
  tone,
  children,
  className,
}: {
  tone: Tone;
  children: ReactNode;
  className?: string;
}) {
  return (
    <span
      className={cn(
        "inline-flex items-center gap-1.5 rounded-full border px-2 text-xs leading-[18px] font-medium whitespace-nowrap",
        tones[tone],
        className,
      )}
    >
      <span aria-hidden="true" className="size-1.5 rounded-full bg-current" />
      {children}
    </span>
  );
}

export function Chip({ children, className }: { children: ReactNode; className?: string }) {
  return (
    <span
      className={cn(
        "inline-flex items-center rounded-sm border border-line-soft bg-neutral-bg px-1.5 text-[11.5px] leading-[18px] whitespace-nowrap text-fg-2",
        className,
      )}
    >
      {children}
    </span>
  );
}

/** Marks values that come from simulated providers or sample data. */
export function SimulatedTag({ children = "Simulated" }: { children?: ReactNode }) {
  return <Chip className="border-neutral-line">{children}</Chip>;
}

export function Kbd({ children }: { children: ReactNode }) {
  return (
    <kbd className="rounded-sm border border-line bg-surface px-1.5 font-sans text-2xs leading-4 text-muted">
      {children}
    </kbd>
  );
}
