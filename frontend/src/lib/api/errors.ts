import { ApiError } from "./client";

/** Field-level messages from a validation_failed / conflict envelope, keyed by field name. */
export function fieldErrors(error: unknown): Record<string, string> {
  if (!(error instanceof ApiError)) return {};
  return Object.fromEntries(error.details.map((d) => [d.field, d.issue]));
}

/** A sentence safe to show in a toast or notice. */
export function errorMessage(
  error: unknown,
  fallback = "Something went wrong. Try again.",
): string {
  if (error instanceof ApiError) {
    if (error.code === "network_error")
      return "You're offline or Agent OS can't be reached. Try again when you're back online.";
    return error.message || fallback;
  }
  return fallback;
}
