import type { ReactNode } from "react";

/** Page title, description and the page's single primary action (rightmost). */
export function PageHeader({
  title,
  description,
  meta,
  actions,
  eyebrow,
}: {
  title: ReactNode;
  description?: ReactNode;
  meta?: ReactNode;
  actions?: ReactNode;
  eyebrow?: ReactNode;
}) {
  return (
    <header className="flex flex-wrap items-end gap-4">
      <div className="min-w-0 flex-1">
        {eyebrow ? (
          <div className="mb-2 text-xs font-semibold tracking-[0.12em] text-accent-text uppercase">
            {eyebrow}
          </div>
        ) : null}
        <div className="flex flex-wrap items-center gap-x-3 gap-y-1">
          <h1 className="text-display font-semibold tracking-[-0.045em]">{title}</h1>
          {meta}
        </div>
        {description ? (
          <p className="mt-2 max-w-[65ch] text-base text-fg-2">{description}</p>
        ) : null}
      </div>
      {actions ? <div className="flex flex-wrap items-center gap-2">{actions}</div> : null}
    </header>
  );
}
