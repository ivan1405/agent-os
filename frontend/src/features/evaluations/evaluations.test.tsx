import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { findPage, renderApp, signInAs } from "@/test/render";

describe("Evaluations", () => {
  it("lists datasets with their latest result", async () => {
    signInAs("alan@northwind.example");
    renderApp("/evaluations");
    await findPage("Evaluations");
    const table = await screen.findByRole("region", { name: "Evaluation datasets" });
    expect(within(table).getByText("PO matching")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Run evaluation" })).not.toBeInTheDocument();
  });

  it("scores supplied outputs and shows case results", async () => {
    signInAs("grace@northwind.example");
    const { user } = renderApp("/evaluations");
    await findPage("Evaluations");
    await screen.findByRole("region", { name: "Evaluation datasets" });
    await user.click(screen.getByRole("button", { name: "Run evaluation" }));
    const dialog = await screen.findByRole("dialog", { name: "Run evaluation" });
    await within(dialog).findByDisplayValue(/case_id/);
    await user.click(within(dialog).getByRole("button", { name: "Run" }));
    const results = await screen.findByRole("region", { name: "Case results" });
    expect(within(results).getAllByText("Failed").length).toBeGreaterThan(0);
  });
});
