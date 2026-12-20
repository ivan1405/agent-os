import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DEV_TENANTS } from "@/features/identity/devAccounts";
import { db } from "@/mocks/db";
import { findPage, renderApp, signInAs } from "@/test/render";

const northwind = DEV_TENANTS[0];

describe("Studio", () => {
  it("checks for similar agents from the draft description and still creates a draft", async () => {
    signInAs("grace@northwind.example");
    const { user } = renderApp("/studio");
    await findPage("Studio");
    await user.click(screen.getByRole("button", { name: "New agent" }));
    const dialog = within(await screen.findByRole("dialog", { name: "New agent" }));
    expect(dialog.queryByText("Check before you build")).toBeNull();
    await user.type(
      dialog.getByLabelText("Description"),
      "Classifies supplier invoices and flags purchase-order mismatches.",
    );
    expect(await dialog.findByText("Check before you build")).toBeVisible();
    expect(dialog.getByRole("link", { name: "Invoice Triage" })).toBeVisible();
    await user.type(dialog.getByLabelText(/^Name/), "Invoice Triage Helper");
    await user.type(dialog.getByLabelText("Instructions"), "Classify a supplied invoice.");
    await user.click(dialog.getByRole("button", { name: "Create draft" }));
    await findPage("Invoice Triage Helper");
  });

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
    await user.click(screen.getByRole("button", { name: /switch organization/i }));
    await user.click(await screen.findByRole("menuitem", { name: /Contoso Retail/ }));
    expect(await screen.findByText("Discard unsaved changes?")).toBeInTheDocument();
    expect(db.session?.tenantId).toBe(northwind.id);
  });

  it("saves with the draft revision, publishes and runs the exact version", async () => {
    signInAs("grace@northwind.example");
    const draft = db.tenants[northwind.id]!.drafts.find((d) => d.base_version)!;
    const { user } = renderApp(`/studio/${draft.id}`);
    await findPage(draft.name);
    await user.click(await screen.findByRole("button", { name: /^Run$/ }));
    expect(await screen.findByText("Ran", { exact: true })).toBeInTheDocument();
    expect(screen.getByText(new RegExp(`^${draft.name} v\\d+$`))).toBeInTheDocument();
    await user.type(screen.getByLabelText("Instructions"), " Always cite the PO.");
    await user.click(screen.getByRole("button", { name: "Save draft" }));
    expect(await screen.findByText(/^Saved revision \d+\.$/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /^Publish v\d+$/ }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: /^Publish v\d+$/ }));
    expect(await screen.findByText(/ from revision \d+\.$/)).toBeInTheDocument();
  });

  it("is not available to viewers", async () => {
    signInAs("alan@northwind.example");
    renderApp("/studio");
    expect(await screen.findByText("You don't have access")).toBeInTheDocument();
  });
});
