import { useMutation } from "@tanstack/react-query";
import { useEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { PageFrame } from "@/app/shell/PageFrame";
import { ButtonLink } from "@/components/ui/Button";
import { PageHeader } from "@/components/ui/PageHeader";
import { Panel } from "@/components/ui/Panel";
import { InlineNotice, LoadingState } from "@/components/ui/States";
import { api } from "@/lib/api/client";
import { errorMessage } from "@/lib/api/errors";
import { CONNECTIONS_PATH, type Connection } from "../api";
import { ScopePicker, scopeTitle } from "../components/AccountConnections";

type Callback = { code: string | null; state: string | null; error: string | null };

function readCallback(search: string): Callback {
  const params = new URLSearchParams(search);
  return { code: params.get("code"), state: params.get("state"), error: params.get("error") };
}

export function ConnectionCallbackPage() {
  const navigate = useNavigate();
  const location = useLocation();
  const [callback] = useState(() => readCallback(location.search));
  const sent = useRef(false);
  const complete = useMutation({
    mutationFn: (body: { code: string; state: string }) =>
      api<Connection>(`${CONNECTIONS_PATH}/sign-in/complete`, { method: "POST", body }),
  });
  const { mutate } = complete;
  useEffect(() => {
    // The one-time code must not stay in the address bar or the browser history.
    if (location.search) void navigate(location.pathname, { replace: true });
  }, [location.pathname, location.search, navigate]);
  useEffect(() => {
    if (sent.current || !callback.code || !callback.state) return;
    sent.current = true;
    mutate({ code: callback.code, state: callback.state });
  }, [callback, mutate]);
  const failed = callback.error
    ? callback.error === "access_denied"
      ? "Sign-in was cancelled or access was not approved."
      : "The provider could not complete the sign-in. Try again."
    : !callback.code || !callback.state
      ? "This page is opened by the provider after you sign in. Start from Ingestion → Connect account."
      : complete.isError
        ? errorMessage(complete.error)
        : null;
  const connection = complete.data;
  return (
    <PageFrame title="Connect account" crumb="Connect account">
      <PageHeader
        title={connection ? scopeTitle(connection.kind) : "Finishing sign-in"}
        description={
          connection
            ? `Signed in${connection.account ? ` as ${connection.account}` : ""}. Agent OS will sync the agents found in your choice.`
            : undefined
        }
      />
      <Panel aria-label="Sign-in result">
        <div className="space-y-4 px-5 py-4">
          {failed ? (
            <>
              <InlineNotice tone="bad">{failed}</InlineNotice>
              <ButtonLink to="/ingestion">Back to Ingestion</ButtonLink>
            </>
          ) : null}
          {!failed && !connection ? <LoadingState label="Finishing sign-in" rows={2} /> : null}
          {connection ? (
            <ScopePicker
              connection={connection}
              onDone={() => void navigate("/ingestion", { replace: true })}
            />
          ) : null}
        </div>
      </Panel>
    </PageFrame>
  );
}
