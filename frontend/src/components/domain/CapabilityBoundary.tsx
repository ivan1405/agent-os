import type { ReactNode } from "react";
import { ModuleUnavailable, NotLicensed, PermissionDenied } from "@/components/ui/States";
import { useModuleState } from "@/lib/capabilities/CapabilitiesProvider";
import { moduleName } from "@/lib/capabilities/modules";

/**
 * Renders a section only when its optional module can serve it. A missing module affects only this
 * section, never the rest of the page.
 */
export function CapabilityBoundary({
  moduleId,
  children,
  hideWhenMissing,
}: {
  moduleId: string;
  children: ReactNode;
  hideWhenMissing?: boolean;
}) {
  const state = useModuleState(moduleId);
  if (state === "available") return <>{children}</>;
  if (hideWhenMissing) return null;
  const name = moduleName(moduleId);
  if (state === "unlicensed") return <NotLicensed name={name} compact />;
  if (state === "forbidden") return <PermissionDenied what={name} compact />;
  return <ModuleUnavailable name={name} compact />;
}
