import { Navigate } from "react-router";
import { LoadingState } from "@/components/ui/States";
import type { FeatureModule } from "../featureModule";
import { useNavModel } from "./useNavModel";
import { PageFrame } from "./PageFrame";
import { EmptyState } from "@/components/ui/States";
import { RequestError } from "@/components/ui/QueryView";

/** Lands on the first page the principal can use (Registry for tenant users, Licensing for operators). */
export function HomeRedirect({ modules }: { modules: readonly FeatureModule[] }) {
  const { query, groups } = useNavModel(modules);
  if (query.isPending) return <LoadingState />;
  const first = groups.flatMap((g) => g.items).find((item) => item.state === "available");
  if (first) return <Navigate to={first.path} replace />;
  return (
    <PageFrame title="Agent OS">
      {query.isError ? (
        <RequestError
          error={query.error}
          moduleName="Capabilities"
          onRetry={() => void query.refetch()}
        />
      ) : (
        <EmptyState title="Nothing to show yet">
          No modules are available for your role in this organization.
        </EmptyState>
      )}
    </PageFrame>
  );
}
