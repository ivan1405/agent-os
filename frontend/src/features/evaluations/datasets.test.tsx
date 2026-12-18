import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { findPage, renderApp, signInAs } from "@/test/render";

describe("Evaluation datasets", () => {
  it("creates a dataset with exact-match cases for an agent", async () => {
    signInAs("grace@northwind.example");
    const { user } = renderApp("/evaluations");
    await findPage("Evaluations");
    await user.click(await screen.findByRole("button", { name: "New dataset" }));
    const dialog = await screen.findByRole("dialog", { name: "New dataset" });
    const agent = within(dialog).getByLabelText(/^Agent/);
    await waitFor(() => expect(within(agent).getAllByRole("option").length).toBeGreaterThan(1));
    await user.selectOptions(agent, within(agent).getAllByRole("option")[1]!);
    await user.type(within(dialog).getByLabelText(/^Name/), "Receipts");
    await user.type(within(dialog).getByLabelText("Case 1 name"), "taxi");
    await user.type(within(dialog).getByLabelText("Case 1 input"), "Taxi receipt 12.50");
    await user.type(within(dialog).getByLabelText("Case 1 expected output"), "travel");
    await user.click(within(dialog).getByRole("button", { name: "Create dataset" }));
    expect(await screen.findByText("Created Receipts with 1 case.")).toBeInTheDocument();
    const datasets = screen.getByRole("region", { name: "Evaluation datasets" });
    expect((await within(datasets).findAllByText("Receipts")).length).toBeGreaterThan(0);
  });
});
