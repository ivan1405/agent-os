import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { findPage, renderApp, signInAs } from "@/test/render";

describe("Usage & cost", () => {
  it("shows cost with units, freshness and simulated labels", async () => {
    signInAs("ada@northwind.example");
    renderApp("/usage");
    await findPage("Usage & cost");
    expect(await screen.findByText("Estimated cost")).toBeInTheDocument();
    expect(await screen.findAllByText(/UTC/)).not.toHaveLength(0);
    expect(screen.getAllByText(/Simulated|sim\./).length).toBeGreaterThan(0);
  });

  it("keeps filters in the URL", async () => {
    signInAs("ada@northwind.example");
    const { router } = renderApp("/usage?group=model");
    await findPage("Usage & cost");
    expect(router.state.location.search).toContain("group=model");
  });
});
