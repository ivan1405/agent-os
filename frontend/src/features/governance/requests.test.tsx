import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { findPage, renderApp, signInAs } from "@/test/render";

describe("Approval requests and policies", () => {
  it("lets a builder request approval for an exact version and channel", async () => {
    signInAs("grace@northwind.example");
    const { user } = renderApp("/approvals");
    await findPage("Approvals");
    await user.click(await screen.findByRole("button", { name: "Request approval" }));
    const dialog = await screen.findByRole("dialog", { name: "Request approval" });
    const agent = within(dialog).getByLabelText(/^Agent/);
    await waitFor(() => expect(within(agent).getAllByRole("option").length).toBeGreaterThan(1));
    await user.selectOptions(agent, within(agent).getAllByRole("option")[1]!);
    expect((within(dialog).getByLabelText(/^Version/) as HTMLInputElement).value).toMatch(/^\d+$/);
    await user.selectOptions(within(dialog).getByLabelText(/^Channel/), "claude");
    await user.click(within(dialog).getByRole("button", { name: "Request approval" }));
    expect(
      await screen.findByText(/^Requested approval of .+ v\d+: Publish to a channel · Claude\.$/),
    ).toBeInTheDocument();
  });

  it("lets an admin add a policy and change which actions need approval", async () => {
    signInAs("ada@northwind.example");
    const { user } = renderApp("/approvals?tab=policies");
    await findPage("Approvals");
    await user.click(await screen.findByRole("button", { name: "New policy" }));
    const dialog = await screen.findByRole("dialog", { name: "New policy" });
    await user.type(within(dialog).getByLabelText(/^Name/), "Claude needs evaluation");
    await user.selectOptions(within(dialog).getByLabelText(/^Channel/), "claude");
    await user.click(within(dialog).getByRole("button", { name: "Create policy" }));
    expect(await screen.findByText("Created policy Claude needs evaluation.")).toBeInTheDocument();
    const policies = screen.getAllByRole("region", { name: "Policies" }).at(-1)!;
    expect(await within(policies).findByText("Claude needs evaluation")).toBeInTheDocument();

    const requirements = await screen.findByRole("region", { name: "Approval requirements" });
    await user.click(await within(requirements).findByLabelText("Run"));
    await user.click(within(requirements).getByRole("button", { name: "Save requirements" }));
    expect(await screen.findByText("Approval requirements saved.")).toBeInTheDocument();
  });
});
