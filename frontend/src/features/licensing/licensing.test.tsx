import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { findPage, renderApp, signInAs } from "@/test/render";

describe("Licensing", () => {
  it("shows tenant admins their licences read-only", async () => {
    signInAs("ada@northwind.example");
    renderApp("/admin/modules");
    await findPage("Modules & licenses");
    const licences = await screen.findByRole("region", { name: "Licences" });
    expect((await within(licences).findAllByText("Active")).length).toBeGreaterThan(0);
    expect(screen.queryByRole("button", { name: /^Suspend/ })).not.toBeInTheDocument();
  });

  it("lets the platform operator suspend and reactivate a licence", async () => {
    signInAs("operator@agentos.example");
    const { user } = renderApp("/admin/modules");
    await findPage("Modules & licenses");
    const licences = await screen.findByRole("region", { name: "Licences" });
    await user.click((await within(licences).findAllByRole("button", { name: /^Suspend/ }))[0]!);
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Reason"), "Contract paused");
    await user.click(within(dialog).getByRole("button", { name: "Suspend licence" }));
    expect(await screen.findByText(/ suspended\.$/)).toBeInTheDocument();
    await user.click(await within(licences).findByRole("button", { name: /^Reactivate/ }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Reactivate licence" }),
    );
    expect(await screen.findByText(/ reactivated\.$/)).toBeInTheDocument();
  });

  it("lets the platform operator reactivate a revoked licence", async () => {
    signInAs("operator@agentos.example");
    const { user } = renderApp("/admin/modules");
    await findPage("Modules & licenses");
    const licences = await screen.findByRole("region", { name: "Licences" });
    await user.click((await within(licences).findAllByRole("button", { name: /^Revoke/ }))[0]!);
    const dialog = await screen.findByRole("dialog");
    await user.type(within(dialog).getByLabelText("Reason"), "Contract ended");
    await user.click(within(dialog).getByRole("button", { name: "Revoke licence" }));
    expect(await screen.findByText(/ revoked\.$/)).toBeInTheDocument();
    await user.click(await within(licences).findByRole("button", { name: /^Reactivate/ }));
    await user.click(
      within(await screen.findByRole("dialog")).getByRole("button", { name: "Reactivate licence" }),
    );
    expect(await screen.findByText(/ reactivated\.$/)).toBeInTheDocument();
  });
});
