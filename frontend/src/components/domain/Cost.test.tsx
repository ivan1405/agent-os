import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { CostValue, PricingBadge } from "./Cost";

describe("CostValue", () => {
  it("never renders missing cost as $0", () => {
    render(<CostValue cost={null} status="unpriced" />);
    expect(screen.getByText("Not metered")).toBeInTheDocument();
    expect(screen.queryByText(/\$0/)).not.toBeInTheDocument();
  });

  it("labels simulated amounts", () => {
    render(<CostValue cost="12.50" status="simulated" />);
    expect(screen.getByText("$12.50", { exact: false })).toBeInTheDocument();
    expect(screen.getByTitle(/Simulated/)).toHaveTextContent("sim.");
  });

  it("flags mixed pricing", () => {
    render(<CostValue cost="3.10" status="mixed" />);
    expect(screen.getByTitle("Includes unpriced or simulated usage")).toHaveTextContent("*");
  });
});

describe("PricingBadge", () => {
  it("shows the pricing state", () => {
    const { rerender } = render(<PricingBadge status="unpriced" rateVersion={null} />);
    expect(screen.getByText("No rate")).toBeInTheDocument();
    rerender(<PricingBadge status="simulated" rateVersion={null} />);
    expect(screen.getByText("Simulated")).toBeInTheDocument();
    rerender(<PricingBadge status="priced" rateVersion="2026-12-a" />);
    expect(screen.getByText("2026-12-a")).toBeInTheDocument();
  });
});
