import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { findPage, renderApp, signInAs } from "@/test/render";

describe("Members", () => {
  it("lets an admin change a member's role", async () => {
    signInAs("ada@northwind.example");
    const { user } = renderApp("/admin/members");
    await findPage("Members");
    await user.selectOptions(await screen.findByLabelText("Role for Grace Hopper"), "viewer");
    expect(await screen.findByText("Grace Hopper is now viewer.")).toBeInTheDocument();
  });
});
