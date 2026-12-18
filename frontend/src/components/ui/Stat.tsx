import type { ReactNode } from "react";
import { cn } from "./cn";

export function StatGrid({ children, label }: { children: ReactNode; label: string }) {
  return (
    <section
      aria-label={label}
      className="grid grid-cols-2 overflow-hidden rounded-lg border border-line bg-surface sm:grid-cols-3 xl:grid-cols-5 [&>*]:border-line [&>*]:border-r [&>*]:border-b"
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
}: {
  label: ReactNode;
  value: ReactNode;
  unit?: ReactNode;
  detail?: ReactNode;
  info?: ReactNode;
  className?: string;
}) {
  return (
    <div className={cn("-mr-px -mb-px min-w-0 px-4 py-3.5", className)}>
      <div className="flex items-center gap-1.5 text-xs text-fg-2">
        {label}
        {info}
      </div>
      <div className="mt-1 text-2xl font-semibold tracking-[-0.02em]">
        <span className="num">{value}</span>
        {unit ? <small className="ml-1 text-sm font-medium text-muted">{unit}</small> : null}
      </div>
      {detail ? <div className="mt-0.5 text-xs text-muted">{detail}</div> : null}
    </div>
  );
}
