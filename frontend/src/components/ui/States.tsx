import {
  CircleAlert,
  CloudOff,
  Inbox,
  Lock,
  PlugZap,
  RefreshCw,
  ShieldX,
  TriangleAlert,
  WifiOff,
} from "lucide-react";
import type { ReactNode } from "react";
import type { ApiError } from "@/lib/api/client";
import type { Freshness } from "@/lib/api/types";
import { formatDateTime } from "@/lib/format";
import { Button } from "./Button";
import { cn } from "./cn";

function StateBox({
  icon,
  title,
  children,
  action,
  tone = "neutral",
  role,
  compact,
}: {
  icon: ReactNode;
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  tone?: "neutral" | "bad" | "warn";
  role?: "alert" | "status";
  compact?: boolean;
}) {
  return (
    <div
      role={role}
      className={cn(
        "flex flex-col items-center justify-center gap-2 text-center",
        compact ? "px-4 py-6" : "px-6 py-14",
      )}
    >
      <span
        aria-hidden="true"
        className={cn(
          "mb-1 grid size-11 place-items-center rounded-lg border shadow-card [&_svg]:size-5",
          tone === "bad" && "border-bad-line bg-bad-bg text-bad-fg",
          tone === "warn" && "border-warn-line bg-warn-bg text-warn-fg",
          tone === "neutral" && "border-line bg-surface-2 text-fg-2",
        )}
      >
        {icon}
      </span>
      <h2 className="text-base font-semibold">{title}</h2>
      {children ? <div className="max-w-md text-sm text-fg-2">{children}</div> : null}
      {action ? <div className="mt-2 flex flex-wrap justify-center gap-2">{action}</div> : null}
    </div>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return (
    <div
      aria-hidden="true"
      className={cn("rounded-md bg-neutral-bg motion-safe:animate-pulse", className)}
    />
  );
}

export function LoadingState({ label = "Loading", rows = 5 }: { label?: string; rows?: number }) {
  return (
    <div role="status" aria-live="polite" className="flex flex-col gap-2.5 p-4">
      <span className="sr-only">{label}…</span>
      {Array.from({ length: rows }, (_, i) => (
        <Skeleton key={i} className="h-9" />
      ))}
    </div>
  );
}

export function EmptyState({
  title,
  children,
  action,
  compact,
}: {
  title: string;
  children?: ReactNode;
  action?: ReactNode;
  compact?: boolean;
}) {
  return (
    <StateBox icon={<Inbox />} title={title} action={action} compact={compact}>
      {children}
    </StateBox>
  );
}

export function ErrorState({
  error,
  onRetry,
  compact,
}: {
  error: ApiError | Error;
  onRetry?: () => void;
  compact?: boolean;
}) {
  const correlation = "correlationId" in error ? error.correlationId : undefined;
  return (
    <StateBox
      icon={<CircleAlert />}
      tone="bad"
      role="alert"
      title="Something went wrong"
      compact={compact}
      action={
        onRetry ? (
          <Button icon={<RefreshCw />} onClick={onRetry}>
            Try again
          </Button>
        ) : null
      }
    >
      <p>{error.message}</p>
      {correlation ? (
        <p className="mt-1 text-xs text-muted">
          Reference: <span className="code">{correlation}</span>
        </p>
      ) : null}
    </StateBox>
  );
}

export function PermissionDenied({
  what = "this page",
  compact,
}: {
  what?: string;
  compact?: boolean;
}) {
  return (
    <StateBox
      icon={<ShieldX />}
      tone="warn"
      role="alert"
      title="You don't have access"
      compact={compact}
    >
      Your role in this organization cannot open {what}. Ask an organization admin if you need
      access.
    </StateBox>
  );
}

export function ModuleUnavailable({
  name,
  compact,
  onRetry,
}: {
  name: string;
  compact?: boolean;
  onRetry?: () => void;
}) {
  return (
    <StateBox
      icon={<CloudOff />}
      tone="warn"
      role="alert"
      title={`${name} is unavailable`}
      compact={compact}
      action={
        onRetry ? (
          <Button icon={<RefreshCw />} onClick={onRetry}>
            Check again
          </Button>
        ) : null
      }
    >
      The {name} service is not running or not ready. Everything else keeps working; this view
      recovers when the service starts.
    </StateBox>
  );
}

export function NotLicensed({ name, compact }: { name: string; compact?: boolean }) {
  return (
    <StateBox icon={<Lock />} title={`${name} is not licensed`} compact={compact}>
      This organization has no active licence for {name}. A platform operator can grant it in
      Modules &amp; licenses.
    </StateBox>
  );
}

export function OfflineState({ onRetry, compact }: { onRetry?: () => void; compact?: boolean }) {
  return (
    <StateBox
      icon={<WifiOff />}
      tone="warn"
      role="alert"
      title="You are offline"
      compact={compact}
      action={
        onRetry ? (
          <Button icon={<RefreshCw />} onClick={onRetry}>
            Retry
          </Button>
        ) : null
      }
    >
      Reconnect to load this data. Changes are disabled while offline.
    </StateBox>
  );
}

export function NotFoundState({ what = "page" }: { what?: string }) {
  return (
    <StateBox icon={<PlugZap />} title={`This ${what} does not exist`}>
      It may have been removed, or the link is wrong.
    </StateBox>
  );
}

/** Banner for read models that report partial data (an optional source was unavailable). */
export function PartialDataBanner({ freshness }: { freshness?: Freshness | null }) {
  if (!freshness?.partial) return null;
  const missing = freshness.missing_sources?.join(", ");
  return (
    <div
      role="status"
      className="flex items-start gap-2 rounded-md border border-warn-line bg-warn-bg px-3 py-2 text-sm text-warn-fg"
    >
      <TriangleAlert aria-hidden="true" className="mt-0.5 size-4 shrink-0" />
      <span>
        <strong className="font-semibold">Partial data.</strong>{" "}
        {missing ? `Missing: ${missing}. ` : ""}Totals exclude sources that did not respond; they
        fill in when the source recovers.
        <span className="sr-only"> Data as of {formatDateTime(freshness.as_of)}.</span>
      </span>
    </div>
  );
}

export function InlineNotice({
  tone = "neutral",
  children,
}: {
  tone?: "neutral" | "warn" | "bad" | "ok";
  children: ReactNode;
}) {
  return (
    <div
      role={tone === "bad" ? "alert" : "status"}
      className={cn(
        "rounded-md border px-3 py-2 text-sm",
        tone === "neutral" && "border-line bg-surface-2 text-fg-2",
        tone === "warn" && "border-warn-line bg-warn-bg text-warn-fg",
        tone === "bad" && "border-bad-line bg-bad-bg text-bad-fg",
        tone === "ok" && "border-ok-line bg-ok-bg text-ok-fg",
      )}
    >
      {children}
    </div>
  );
}
