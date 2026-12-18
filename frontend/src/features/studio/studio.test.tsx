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

  it("asks before a tenant switch discards unsaved changes", async () => {
    signInAs("linus@both.example", "northwind");
    const draft = db.tenants[northwind.id]!.drafts[0]!;
    const { user } = renderApp(`/studio/${draft.id}`);
    await findPage(draft.name);
    await user.type(await screen.findByLabelText("Instructions"), " Always cite the PO.");
    await user.click(screen.getByRole("button", { name: /switch tenant/i }));
    await user.click(await screen.findByRole("menuitem", { name: /Contoso Retail/ }));
    expect(await screen.findByText("Discard unsaved changes?")).toBeInTheDocument();
    expect(db.session?.tenantId).toBe(northwind.id);
  });

  it("is not available to viewers", async () => {
    signInAs("alan@northwind.example");
    renderApp("/studio");
    expect(await screen.findByText("You don't have access")).toBeInTheDocument();
  });
});
