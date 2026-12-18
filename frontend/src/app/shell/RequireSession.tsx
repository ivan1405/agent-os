import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router";
import { Button } from "@/components/ui/Button";
import { LoadingState } from "@/components/ui/States";
import { useSession } from "@/lib/auth/session";

export function RequireSession({ children }: { children: ReactNode }) {
  const session = useSession();
  const location = useLocation();
  if (session.status === "loading") {
    return (
      <div className="mx-auto max-w-md pt-24">
        <LoadingState label="Signing you in" rows={3} />
      </div>
    );
  }
  if (session.status === "error") {
    return (
      <main className="mx-auto flex max-w-md flex-col items-center gap-3 px-6 pt-24 text-center">
        <h1 className="text-xl font-semibold">Agent OS can't reach the identity service</h1>
        <p className="text-fg-2">Check that the stack is running, then try again.</p>
        <Button variant="primary" onClick={session.retry}>
          Try again
        </Button>
      </main>
    );
  }
  if (session.status === "anonymous") {
    const next = `${location.pathname}${location.search}`;
    return (
      <Navigate
        to={next === "/" ? "/sign-in" : `/sign-in?next=${encodeURIComponent(next)}`}
        replace
      />
    );
  }
  return <>{children}</>;
}
