import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { findPage, renderApp, signInAs } from "@/test/render";

describe("Marketplace", () => {
  it("launches a listing through the published launch handoff", async () => {
    signInAs("ada@northwind.example");
    const { user } = renderApp("/marketplace");
    await findPage("Marketplace");
    const listings = await screen.findByRole("list", { name: "Listings" });
    await user.click(within(listings).getAllByRole("button", { name: /^Launch / })[0]!);
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Launch" }));
    expect(
      await within(dialog).findByText(/Authorized for|runs outside Agent OS/),
    ).toBeInTheDocument();
  });
});
