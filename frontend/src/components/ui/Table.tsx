import type { ComponentProps } from "react";
import { cn } from "./cn";

/** Scrolls horizontally on narrow screens instead of clipping columns. */
export function Table({ className, label, ...rest }: ComponentProps<"table"> & { label: string }) {
  return (
    <div className="overflow-x-auto" role="region" aria-label={label} tabIndex={0}>
      <table className={cn("w-full border-collapse text-sm", className)} {...rest} />
    </div>
  );
}

export function TH({ className, align, ...rest }: ComponentProps<"th"> & { align?: "right" }) {
  return (
    <th
      scope="col"
      className={cn(
        "cell-x border-b border-line bg-surface-2 py-2 text-left text-[11.5px] font-medium tracking-[0.04em] whitespace-nowrap text-muted uppercase",
        align === "right" && "text-right",
        className,
      )}
      {...rest}
    />
  );
}

export function TR({ className, ...rest }: ComponentProps<"tr">) {
  return <tr className={cn("border-b border-line-soft last:border-b-0", className)} {...rest} />;
}

export function TD({ className, align, ...rest }: ComponentProps<"td"> & { align?: "right" }) {
  return (
    <td
      className={cn(
        "cell-x row-y align-middle whitespace-nowrap",
        align === "right" && "text-right",
        className,
      )}
      {...rest}
    />
  );
}
