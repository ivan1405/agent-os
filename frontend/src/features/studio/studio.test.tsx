import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DEV_TENANTS } from "@/features/identity/devAccounts";
import { db } from "@/mocks/db";
import { findPage, renderApp, signInAs } from "@/test/render";

const northwind = DEV_TENANTS[0];

describe("Studio", () => {
  it("asks before discarding unsaved changes", async () => {
    signInAs("grace@northwind.example");
    const draft = db.tenants[northwind.id]!.drafts[0]!;
    const { user } = renderApp(`/studio/${draft.id}`);
    await findPage(draft.name);
    await user.type(await screen.findByLabelText("Instructions"), " Always cite the PO.");
    const nav = screen.getByRole("navigation", { name: "Main" });
    await user.click(within(nav).getByRole("link", { name: /Registry/ }));
    expect(await screen.findByText("Discard unsaved changes?")).toBeInTheDocument();
  });

  it("is not available to viewers", async () => {
    signInAs("alan@northwind.example");
    renderApp("/studio");
    expect(await screen.findByText("You don't have access")).toBeInTheDocument();
  });
});
