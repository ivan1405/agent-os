import { useSession } from "@/lib/auth/session";

/**
 * Every server-state key starts with the active tenant so cached data can never leak across a
 * tenant switch: [tenantId, module, ...rest].
 */
export function tenantKey(
  tenantId: string,
  module: string,
  ...rest: unknown[]
): readonly unknown[] {
  return [tenantId, module, ...rest] as const;
}

/** Binds tenantKey to the active tenant (or the operator scope when there is none). */
export function useTenantKey(): (module: string, ...rest: unknown[]) => readonly unknown[] {
  const { tenantId } = useSession();
  return (module, ...rest) => tenantKey(tenantId ?? "platform", module, ...rest);
}
