import { Tabs as RadixTabs } from "radix-ui";
import type { ReactNode } from "react";
import { cn } from "./cn";

export interface TabItem {
  value: string;
  label: ReactNode;
  count?: number | null;
}

const trigger =
  "-mb-px border-b-2 border-transparent px-3 py-2 text-sm font-medium whitespace-nowrap text-fg-2 hover:text-fg data-[state=active]:border-accent data-[state=active]:text-fg";

/** Tabs whose value lives in the caller (usually the URL). */
export function Tabs({
  value,
  onValueChange,
  items,
  label,
  children,
}: {
  value: string;
  onValueChange: (value: string) => void;
  items: TabItem[];
  label: string;
  children?: ReactNode;
}) {
  return (
    <RadixTabs.Root value={value} onValueChange={onValueChange} activationMode="manual">
      <RadixTabs.List
        aria-label={label}
        className="flex gap-0.5 overflow-x-auto border-b border-line"
      >
        {items.map((item) => (
          <RadixTabs.Trigger key={item.value} value={item.value} className={trigger}>
            {item.label}
            {item.count !== undefined && item.count !== null ? (
              <span className="ml-1 font-normal text-muted">{item.count}</span>
            ) : null}
          </RadixTabs.Trigger>
        ))}
      </RadixTabs.List>
      {children}
    </RadixTabs.Root>
  );
}

export function TabPanel({
  value,
  children,
  className,
}: {
  value: string;
  children: ReactNode;
  className?: string;
}) {
  return (
    <RadixTabs.Content value={value} className={cn("pt-4 outline-none", className)}>
      {children}
    </RadixTabs.Content>
  );
}
