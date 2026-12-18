/** Shapes shared by every Agent OS HTTP API (contracts/http/common/v1/components.yaml). */

export type ErrorCode =
  | "bad_request"
  | "validation_failed"
  | "unauthenticated"
  | "forbidden"
  | "module_not_licensed"
  | "module_unavailable"
  | "not_found"
  | "conflict"
  | "precondition_failed"
  | "rate_limited"
  | "dependency_unavailable"
  | "internal_error";

export interface ErrorEnvelope {
  error: {
    code: ErrorCode;
    message: string;
    correlation_id: string;
    details?: { field: string; issue: string }[];
  };
}

/** Cursor page. Cursors are opaque and bound to the tenant. */
export interface Page<T> {
  items: T[];
  next_cursor: string | null;
}

/** Read models that lag their sources report freshness. */
export interface Freshness {
  as_of: string;
  partial: boolean;
  missing_sources?: string[];
}

/** Money is always a decimal string in JSON, never a float. */
export type DecimalString = string;

export type PricingStatus = "priced" | "simulated" | "unpriced" | "mixed";
