import { ChevronRight } from "lucide-react";
import { Link, useMatches } from "react-router";
import type { CrumbHandle } from "../featureModule";
import { useCrumbOverride } from "./crumbs";

interface Crumb {
  label: string;
  to?: string;
}

export function Breadcrumbs() {
  const matches = useMatches();
  const override = useCrumbOverride();
  const crumbs: Crumb[] = [];
  for (const match of matches) {
    const handle = match.handle as CrumbHandle | undefined;
    if (handle?.group) crumbs.push({ label: handle.group });
    if (handle?.crumb) crumbs.push({ label: handle.crumb, to: match.pathname });
  }
  if (override && crumbs.length) crumbs[crumbs.length - 1] = { label: override };
  if (!crumbs.length) return null;
  return (
    <nav aria-label="Breadcrumb" className="min-w-0">
      <ol className="flex min-w-0 items-center gap-1.5 text-[13px] text-muted">
        {crumbs.map((crumb, index) => {
          const last = index === crumbs.length - 1;
          return (
            <li
              key={`${crumb.label}-${index}`}
              className={last ? "min-w-0 truncate" : "hidden shrink-0 items-center gap-1.5 sm:flex"}
            >
              {last ? (
                <span aria-current="page" className="font-medium text-fg">
                  {crumb.label}
                </span>
              ) : crumb.to ? (
                <Link to={crumb.to} className="hover:text-fg">
                  {crumb.label}
                </Link>
              ) : (
                <span>{crumb.label}</span>
              )}
              {!last ? <ChevronRight aria-hidden="true" className="size-3.5" /> : null}
            </li>
          );
        })}
      </ol>
    </nav>
  );
}
