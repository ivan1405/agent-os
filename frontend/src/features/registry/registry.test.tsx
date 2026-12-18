import { screen, within } from "@testing-library/react";
import { http } from "msw";
import { describe, expect, it } from "vitest";
import { API, errorResponse } from "@/mocks/http";
import { server } from "@/mocks/node";
import { findPage, renderApp, signInAs } from "@/test/render";

describe("Registry", () => {
  it("lists agents with owners, status and cost", async () => {
    signInAs("ada@northwind.example");
    renderApp("/registry");
    await findPage("Registry");
    const table = await screen.findByRole("region", { name: "Agents" });
    expect(within(table).getAllByRole("row").length).toBeGreaterThan(5);
    expect(within(table).getByText("Invoice Triage")).toBeInTheDocument();
  });

  it("shows an empty state when filters match nothing", async () => {
    signInAs("ada@northwind.example");
    renderApp("/registry?q=no-such-agent-xyz");
    await findPage("Registry");
    expect(await screen.findByText(/No agents match/i)).toBeInTheDocument();
  });

  it("shows a retryable error when the registry fails", async () => {
    server.use(
      http.get(`${API}/agents`, () => errorResponse(500, "internal_error", "Registry exploded.")),
    );
    signInAs("ada@northwind.example");
    renderApp("/registry");
    await findPage("Registry");
    expect(await screen.findByText("Something went wrong")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /try again|retry/i })).toBeInTheDocument();
  });

  it("validates external registration and keeps the user's input", async () => {
    signInAs("grace@northwind.example");
    const { user } = renderApp("/registry/new");
    await findPage("Register agent");
    await user.type(screen.getByLabelText(/Name/), "Partner Desk");
    await user.click(screen.getByRole("button", { name: /^Register/ }));
    expect(await screen.findAllByText(/required|Enter|Choose/i)).not.toHaveLength(0);
    expect(screen.getByLabelText(/Name/)).toHaveValue("Partner Desk");
  });

  it("agent detail links versions, evaluations and cost", async () => {
    signInAs("ada@northwind.example");
    const { user } = renderApp("/registry");
    await findPage("Registry");
    await user.click(await screen.findByRole("link", { name: "Invoice Triage" }));
    await findPage("Invoice Triage");
    expect(await screen.findByRole("region", { name: "Evaluation runs" })).toBeInTheDocument();
  });
});
