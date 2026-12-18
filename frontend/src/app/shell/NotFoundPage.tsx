import { ButtonLink } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";
import { NotFoundState } from "@/components/ui/States";
import { PageFrame } from "./PageFrame";

export function NotFoundPage() {
  return (
    <PageFrame title="Not found" crumb="Not found">
      <PageHeader title="Page not found" />
      <NotFoundState />
      <div className="flex justify-center">
        <ButtonLink to="/">Go to start page</ButtonLink>
      </div>
    </PageFrame>
  );
}
