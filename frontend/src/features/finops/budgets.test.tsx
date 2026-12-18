import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { findPage, renderApp, signInAs } from "@/test/render";

describe("Price versions", () => {
  it("lets an admin reprice past usage with an audited reason", async () => {
    signInAs("ada@northwind.example");
    const { user } = renderApp("/budgets?tab=rates");
    await findPage("Budgets & rates");
    await user.click(await screen.findByRole("button", { name: "Reprice usage" }));
    const dialog = await screen.findByRole("dialog", { name: "Reprice usage" });
    await user.type(within(dialog).getByLabelText(/^Reason/), "Apply the new list price");
    await user.click(within(dialog).getByRole("button", { name: "Reprice" }));
    expect(await screen.findByText(/^Repriced 0 of [\d,]+ usage lines?\.$/)).toBeInTheDocument();
    expect(screen.queryByRole("dialog", { name: "Reprice usage" })).not.toBeInTheDocument();
  });

  it("asks for a reason before repricing", async () => {
    signInAs("ada@northwind.example");
    const { user } = renderApp("/budgets?tab=rates");
    await findPage("Budgets & rates");
    await user.click(await screen.findByRole("button", { name: "Reprice usage" }));
    const dialog = await screen.findByRole("dialog", { name: "Reprice usage" });
    await user.click(within(dialog).getByRole("button", { name: "Reprice" }));
    expect(
      await within(dialog).findByText("Enter a reason of at least 3 characters."),
    ).toBeInTheDocument();
  });

  it("hides repricing from builders", async () => {
    signInAs("grace@northwind.example");
    renderApp("/budgets?tab=rates");
    await findPage("Budgets & rates");
    expect(await screen.findByRole("tab", { name: "Price versions" })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Reprice usage" })).not.toBeInTheDocument();
  });
});
