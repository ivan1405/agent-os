import { Outlet } from "react-router";
import {
  LoadingState,
  ModuleUnavailable,
  NotLicensed,
  PermissionDenied,
} from "@/components/ui/States";
import { RequestError } from "@/components/ui/QueryView";
import { useCapabilitiesQuery } from "@/lib/capabilities/CapabilitiesProvider";
import { moduleName } from "@/lib/capabilities/modules";
import { moduleState } from "@/lib/capabilities/state";
import { PageHeader } from "@/components/ui/PageHeader";
import { PageFrame } from "./shell/PageFrame";

/** Mounts a feature's pages only when its module is available, licensed and permitted. */
export function FeatureGate({ moduleId }: { moduleId: string }) {
  const capabilities = useCapabilitiesQuery();
  const name = moduleName(moduleId);

  if (capabilities.isPending) return <LoadingState label="Checking access" />;
  if (capabilities.isError && !capabilities.data) {
    return (
      <PageFrame title={name}>
        <PageHeader title={name} />
        <RequestError
          error={capabilities.error}
          moduleName="Capabilities"
          onRetry={() => void capabilities.refetch()}
        />
      </PageFrame>
    );
  }
  switch (moduleState(capabilities.data, moduleId)) {
    case "available":
      return <Outlet />;
    case "unlicensed":
      return (
        <PageFrame title={name}>
          <PageHeader title={name} />
          <NotLicensed name={name} />
        </PageFrame>
      );
    case "forbidden":
      return (
        <PageFrame title={name}>
          <PageHeader title={name} />
          <PermissionDenied what={name} />
        </PageFrame>
      );
    case "unavailable":
    case "unknown":
      return (
        <PageFrame title={name}>
          <PageHeader title={name} />
          <ModuleUnavailable name={name} onRetry={() => void capabilities.refetch()} />
        </PageFrame>
      );
  }
}
