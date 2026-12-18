import { useEffect, type ReactNode } from "react";
import { useCrumbTitle } from "./crumbs";

/** Standard page container; sets the document title and the last breadcrumb. */
export function PageFrame({
  title,
  crumb,
  children,
}: {
  title: string;
  crumb?: string;
  children: ReactNode;
}) {
  useCrumbTitle(crumb);
  useEffect(() => {
    document.title = `${title} · Agent OS`;
  }, [title]);
  return (
    <div className="page-gap mx-auto flex w-full max-w-[1600px] flex-col px-4 pt-5 pb-10 sm:px-7 sm:pt-6">
      {children}
    </div>
  );
}
