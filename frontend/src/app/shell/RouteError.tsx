import { isRouteErrorResponse, useRouteError } from "react-router";
import { ErrorState } from "@/components/ui/States";

/** Last-resort boundary: a crash in one page never blanks the whole app. */
export function RouteError() {
  const error = useRouteError();
  const message = isRouteErrorResponse(error)
    ? `${error.status} ${error.statusText}`
    : error instanceof Error
      ? error.message
      : "Unexpected error";
  return (
    <main className="mx-auto max-w-lg px-6 pt-20">
      <ErrorState error={new Error(message)} onRetry={() => window.location.reload()} />
    </main>
  );
}
