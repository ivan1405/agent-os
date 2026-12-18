import type { apiGateway } from "@/lib/api/generated";

/** GET /api/v1/me/capabilities (contracts/http/api-gateway/v1/openapi.yaml). */
export type Capabilities = apiGateway.components["schemas"]["CapabilitiesOut"];

/** One module as the current principal sees it: deployed, licensed and the actions it may perform. */
export type ModuleCapability = apiGateway.components["schemas"]["ModuleCapabilityOut"];

/**
 * How a module looks to the current principal, in precedence order:
 * unknown (not in the catalog), unavailable (not running), unlicensed (no grant),
 * forbidden (running and licensed but this principal has no action), available.
 */
export type ModuleState = "unknown" | "unavailable" | "unlicensed" | "forbidden" | "available";
