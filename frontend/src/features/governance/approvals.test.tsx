import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { DEV_TENANTS, DEV_USERS } from "@/features/identity/devAccounts";
import { db } from "@/mocks/db";
import { findPage, renderApp, signInAs } from "@/test/render";

const northwind = DEV_TENANTS[0];
const data = () => db.tenants[northwind.id]!;
const agentName = (id: string) => data().agents.find((a) => a.id === id)!.name;

async function openCard(name: string) {
  const list = await screen.findByRole("list", { name: "Pending requests" });
  return (await within(list).findAllByRole("region", { name: new RegExp(name) }))[0]!;
}

describe("Approvals", () => {
  it("approves a version with passing evaluation evidence", async () => {
    signInAs("ada@northwind.example");
    const pending = data().approvals.find(
      (a) => a.status === "pending" && a.evaluation?.outcome === "passed",
    )!;
    const { user } = renderApp("/approvals");
    await findPage("Approvals");
    const card = await openCard(agentName(pending.agent_id));
    await user.click(within(card).getByRole("button", { name: "Approve" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Approve" }));
    expect(await screen.findByText(/approved for/)).toBeInTheDocument();
    expect(pending.status).toBe("approved");
  });

  it("explains when a policy blocks approval", async () => {
    signInAs("ada@northwind.example");
    const pending = data().approvals.find((a) => a.status === "pending" && !a.evaluation)!;
    const { user } = renderApp("/approvals");
    await findPage("Approvals");
    const card = await openCard(agentName(pending.agent_id));
    await user.click(within(card).getByRole("button", { name: "Approve" }));
    const dialog = await screen.findByRole("dialog");
    await user.click(within(dialog).getByRole("button", { name: "Approve" }));
    expect(await within(dialog).findByText(/needs a passing evaluation/)).toBeInTheDocument();
    expect(pending.status).toBe("pending");
  });

  it("does not let admins decide their own requests", async () => {
    const ada = DEV_USERS.find((u) => u.email === "ada@northwind.example")!;
    const pending = data().approvals.find((a) => a.status === "pending")!;
    pending.requested_by = ada.id;
    signInAs(ada.email);
    renderApp("/approvals");
    await findPage("Approvals");
    const card = await openCard(agentName(pending.agent_id));
    expect(within(card).getByText(/Another admin must decide it/)).toBeInTheDocument();
    expect(within(card).queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
  });

  it("lets viewers review but not decide", async () => {
    signInAs("alan@northwind.example");
    renderApp("/approvals");
    await findPage("Approvals");
    await screen.findByRole("list", { name: "Pending requests" });
    expect(screen.getByText(/Only organization admins can decide them/)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Approve" })).not.toBeInTheDocument();
    expect(screen.queryByRole("tab", { name: "Audit log" })).not.toBeInTheDocument();
  });
});
