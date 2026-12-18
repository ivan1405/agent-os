import type { UseQueryResult } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { ApiError } from "@/lib/api/client";
import {
  ErrorState,
  LoadingState,
  ModuleUnavailable,
  NotFoundState,
  NotLicensed,
  OfflineState,
  PermissionDenied,
} from "./States";

/** Renders the matching state for a failed request. */
export function RequestError({
  error,
  moduleName,
  onRetry,
  compact,
}: {
  error: unknown;
  moduleName: string;
  onRetry?: () => void;
  compact?: boolean;
}) {
  const err = error instanceof Error ? error : new Error("Unexpected error");
  if (err instanceof ApiError) {
    switch (err.code) {
      case "network_error":
        return <OfflineState onRetry={onRetry} compact={compact} />;
      case "forbidden":
        return <PermissionDenied compact={compact} />;
      case "module_not_licensed":
        return <NotLicensed name={moduleName} compact={compact} />;
      case "module_unavailable":
      case "dependency_unavailable":
        return <ModuleUnavailable name={moduleName} onRetry={onRetry} compact={compact} />;
      case "not_found":
        return <NotFoundState what="item" />;
      default:
        break;
    }
  }
  return <ErrorState error={err} onRetry={onRetry} compact={compact} />;
}

/**
 * One place that maps a query to loading, error (offline, forbidden, unlicensed, unavailable),
 * empty and success. Partial data is shown by the page with PartialDataBanner.
 */
export function QueryView<T>({
  query,
  moduleName,
  isEmpty,
  empty,
  loading,
  compact,
  children,
}: {
  query: UseQueryResult<T>;
  moduleName: string;
  isEmpty?: (data: T) => boolean;
  empty?: ReactNode;
  loading?: ReactNode;
  compact?: boolean;
  children: (data: T) => ReactNode;
}) {
  if (query.isPending) return <>{loading ?? <LoadingState />}</>;
  if (query.isError && query.data === undefined) {
    return (
      <RequestError
        error={query.error}
        moduleName={moduleName}
        onRetry={() => void query.refetch()}
        compact={compact}
      />
    );
  }
  const data = query.data as T;
  if (isEmpty?.(data)) return <>{empty}</>;
  return <>{children(data)}</>;
}
