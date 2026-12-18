import type { ErrorCode, ErrorEnvelope } from "./types";

/** Client-side failure codes in addition to the contract's error codes. */
export type ClientErrorCode = ErrorCode | "network_error" | "unexpected_response";

export class ApiError extends Error {
  readonly status: number;
  readonly code: ClientErrorCode;
  readonly correlationId: string | undefined;
  readonly details: { field: string; issue: string }[];

  constructor(
    status: number,
    code: ClientErrorCode,
    message: string,
    correlationId?: string,
    details: { field: string; issue: string }[] = [],
  ) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
    this.correlationId = correlationId;
    this.details = details;
  }
}

export function isApiError(error: unknown, code?: ClientErrorCode): error is ApiError {
  return error instanceof ApiError && (code === undefined || error.code === code);
}

type QueryValue = string | number | boolean | null | undefined | readonly string[];

export interface RequestOptions {
  method?: "GET" | "POST" | "PUT" | "PATCH" | "DELETE";
  query?: Record<string, QueryValue>;
  body?: unknown;
  signal?: AbortSignal;
  /** Skip the one-time refresh-and-retry on 401 (used by the auth endpoints themselves). */
  noRefresh?: boolean;
  headers?: Record<string, string>;
}

/** Random key for `Idempotency-Key` headers; works outside secure contexts too. */
export function idempotencyKey(): string {
  if (typeof crypto.randomUUID === "function") return crypto.randomUUID();
  return Array.from(crypto.getRandomValues(new Uint8Array(16)), (b) =>
    b.toString(16).padStart(2, "0"),
  ).join("");
}

let unauthenticatedHandler: (() => void) | null = null;

/** The session layer registers this to drop to the sign-in page when refresh fails. */
export function onUnauthenticated(handler: (() => void) | null): void {
  unauthenticatedHandler = handler;
}

export function apiUrl(path: string, query?: Record<string, QueryValue>): string {
  const url = new URL(path, window.location.origin);
  for (const [key, value] of Object.entries(query ?? {})) {
    if (value === undefined || value === null || value === "") continue;
    if (Array.isArray(value)) for (const item of value) url.searchParams.append(key, item);
    else url.searchParams.set(key, String(value));
  }
  return url.toString();
}

let refreshing: Promise<boolean> | null = null;

async function refreshSession(): Promise<boolean> {
  refreshing ??= fetch(apiUrl("/api/v1/auth/refresh"), {
    method: "POST",
    credentials: "same-origin",
  })
    .then((response) => response.ok)
    .catch(() => false)
    .finally(() => {
      refreshing = null;
    });
  return refreshing;
}

async function send(path: string, options: RequestOptions): Promise<Response> {
  if (typeof navigator !== "undefined" && navigator.onLine === false) {
    throw new ApiError(0, "network_error", "You are offline.");
  }
  const headers: Record<string, string> = { ...options.headers, Accept: "application/json" };
  let body: BodyInit | undefined;
  if (options.body instanceof FormData) body = options.body;
  else if (options.body !== undefined) {
    headers["Content-Type"] = "application/json";
    body = JSON.stringify(options.body);
  }
  try {
    return await fetch(apiUrl(path, options.query), {
      method: options.method ?? "GET",
      headers,
      body,
      credentials: "same-origin",
      signal: options.signal,
    });
  } catch (error) {
    if (error instanceof DOMException && error.name === "AbortError") throw error;
    throw new ApiError(0, "network_error", "The server could not be reached.");
  }
}

async function toError(response: Response): Promise<ApiError> {
  const correlation = response.headers.get("X-Correlation-Id") ?? undefined;
  try {
    const envelope = (await response.json()) as Partial<ErrorEnvelope>;
    if (envelope.error?.code) {
      const { code, message, correlation_id, details } = envelope.error;
      return new ApiError(response.status, code, message, correlation_id ?? correlation, details);
    }
  } catch {
    // Not an error envelope (for example a proxy error page); fall through.
  }
  const code: ClientErrorCode =
    response.status === 401
      ? "unauthenticated"
      : response.status === 403
        ? "forbidden"
        : response.status === 404
          ? "not_found"
          : response.status === 502 || response.status === 503 || response.status === 504
            ? "dependency_unavailable"
            : "unexpected_response";
  return new ApiError(
    response.status,
    code,
    `Request failed with status ${response.status}.`,
    correlation,
  );
}

/** Calls the gateway with the session cookie. Throws ApiError for every failure. */
export async function api<T>(path: string, options: RequestOptions = {}): Promise<T> {
  let response = await send(path, options);
  if (response.status === 401 && !options.noRefresh) {
    if (await refreshSession()) response = await send(path, options);
    if (response.status === 401) unauthenticatedHandler?.();
  }
  if (!response.ok) throw await toError(response);
  if (response.status === 204) return undefined as T;
  const type = response.headers.get("Content-Type") ?? "";
  if (!type.includes("json")) return (await response.text()) as T;
  return (await response.json()) as T;
}
