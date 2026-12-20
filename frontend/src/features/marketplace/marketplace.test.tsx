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

  it("updates a reaction and posts a comment in the community thread", async () => {
    signInAs("ada@northwind.example");
    const { user } = renderApp("/marketplace");
    const listings = await screen.findByRole("list", { name: "Listings" });
    const post = within(within(listings).getAllByRole("listitem")[0]!);
    const like = post.getByRole("button", { name: /^Like / });
    const liked = like.getAttribute("aria-pressed");
    await user.click(like);
    await post.findByRole("button", { name: /^Like /, pressed: liked !== "true" });
    await user.click(post.getByRole("button", { name: /^Comments on / }));
    const thread = within(await screen.findByRole("dialog", { name: /^Discussion/ }));
    await user.type(
      thread.getByRole("textbox", { name: "Write a comment" }),
      "Helpful in our weekly handoff.",
    );
    await user.click(thread.getByRole("button", { name: "Post comment" }));
    const comments = within(await thread.findByRole("list", { name: "Discussion comments" }));
    expect(await comments.findByText("Helpful in our weekly handoff.")).toBeVisible();
    await user.click(thread.getByRole("button", { name: "Done" }));
    await user.click(post.getByRole("button", { name: /^Comments on / }));
    expect(await screen.findByText("Helpful in our weekly handoff.")).toBeVisible();
  });
});
