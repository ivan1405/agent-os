import { SimulatedTag, StatusPill } from "@/components/ui/Badge";
import type { DecimalString, PricingStatus } from "@/lib/api/types";
import { formatMoney } from "@/lib/format";

/**
 * Estimated cost with its pricing status. Simulated amounts are labelled, unpriced usage never shows
 * a misleading $0, and unmetered agents say so.
 */
export function CostValue({
  cost,
  currency = "USD",
  status,
  precise,
  unmeteredLabel = "Not metered",
}: {
  cost: DecimalString | null | undefined;
  currency?: string;
  status: PricingStatus;
  precise?: boolean;
  unmeteredLabel?: string;
}) {
  if (cost === null || cost === undefined) {
    return <span className="text-muted">{unmeteredLabel}</span>;
  }
  if (status === "simulated") {
    return (
      <span className="num">
        {formatMoney(cost, currency, precise)}{" "}
        <abbr
          title="Simulated: deterministic local provider, no real spend"
          className="text-muted no-underline"
        >
          sim.
        </abbr>
      </span>
    );
  }
  return (
    <span
      className="num"
      title={status === "mixed" ? "Includes unpriced or simulated usage" : undefined}
    >
      {formatMoney(cost, currency, precise)}
      {status === "mixed" ? <span className="text-muted">*</span> : null}
    </span>
  );
}

export function PricingBadge({
  status,
  rateVersion,
}: {
  status: PricingStatus;
  rateVersion: string | null;
}) {
  if (status === "simulated") return <SimulatedTag />;
  if (status === "unpriced") return <StatusPill tone="warn">No rate</StatusPill>;
  return <span className="code text-[12.5px] text-fg-2">{rateVersion ?? "—"}</span>;
}
