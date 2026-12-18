/** GET /api/v1/me/capabilities (contracts/auth/capabilities.example.json). */
export interface ModuleCapability {
  id: string;
  kind: "core" | "optional";
  /** Deployed and ready. */
  available: boolean;
  /** The tenant holds an active grant. Core modules are always licensed. */
  licensed: boolean;
  /** Actions the current principal may perform. */
  actions: string[];
  /** Safe reason code when the module is not usable (for example "not_deployed", "no_grant"). */
  reason?: string | null;
}

export interface Capabilities {
  tenant_id: string | null;
  principal: { user_id: string; role: string | null; platform_operator: boolean };
  generated_at: string;
  modules: ModuleCapability[];
}

/**
 * How a module looks to the current principal, in precedence order:
 * unknown (not in the catalog), unavailable (not running), unlicensed (no grant),
 * forbidden (running and licensed but this principal has no action), available.
 */
export type ModuleState = "unknown" | "unavailable" | "unlicensed" | "forbidden" | "available";
