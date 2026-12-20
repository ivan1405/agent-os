import type { ComponentProps, ReactNode } from "react";
import { cn } from "./cn";

export function Panel({ className, ...rest }: ComponentProps<"section">) {
  return (
    <section
      className={cn(
        "min-w-0 overflow-hidden rounded-lg border border-line bg-surface shadow-card",
        className,
      )}
      {...rest}
    />
  );
}

export function PanelHeader({
  title,
  subtitle,
  actions,
  id,
  as: Heading = "h2",
}: {
  title: ReactNode;
  subtitle?: ReactNode;
  actions?: ReactNode;
  id?: string;
  as?: "h2" | "h3";
}) {
  return (
    <div className="flex flex-wrap items-center gap-x-2.5 gap-y-1 border-b border-line-soft px-4 py-3.5">
      <Heading id={id} className="text-[14px] font-semibold">
        {title}
      </Heading>
      {subtitle ? <span className="text-xs text-muted">{subtitle}</span> : null}
      {actions ? <div className="ml-auto flex flex-wrap items-center gap-2">{actions}</div> : null}
    </div>
  );
}

export function PanelFooter({ className, ...rest }: ComponentProps<"div">) {
  return (
    <div
      className={cn(
        "flex flex-wrap items-center gap-2 border-t border-line px-3.5 py-2.5 text-[12.5px] text-muted",
        className,
      )}
      {...rest}
    />
  );
}

export function KeyValues({
  items,
  className,
}: {
  items: { label: string; value: ReactNode }[];
  className?: string;
}) {
  return (
    <dl
      className={cn("grid grid-cols-[minmax(110px,auto)_1fr] gap-x-4 gap-y-2 text-sm", className)}
    >
      {items.map((item) => (
        <div key={item.label} className="contents">
          <dt className="text-fg-2">{item.label}</dt>
          <dd className="min-w-0 break-words">{item.value}</dd>
        </div>
      ))}
    </dl>
  );
}
