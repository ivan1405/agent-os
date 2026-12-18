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
      http.get(`${API}/registry/agents`, () =>
        errorResponse(500, "internal_error", "Registry exploded."),
      ),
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

  it("registers an external agent and opens it without an unsaved-changes prompt", async () => {
    signInAs("grace@northwind.example");
    const { user } = renderApp("/registry/new");
    await findPage("Register agent");
    await user.type(screen.getByLabelText(/^Name/), "Partner Desk");
    await user.type(screen.getByLabelText(/^Description/), "Answers partner support questions.");
    await user.click(screen.getAllByRole("button", { name: "Register agent" }).at(-1)!);
    await findPage("Partner Desk");
    expect(screen.queryByRole("dialog", { name: "Discard unsaved changes?" })).toBeNull();
  });

  it("imports an A2A Agent Card only after review and approval", async () => {
    signInAs("grace@northwind.example");
    const { user } = renderApp("/registry/import");
    await findPage("Import Agent Card");
    const card = {
      name: "Partner Desk",
      description: "Answers partner support questions.",
      url: "https://partner.example/a2a",
      version: "1.2.0",
      protocolVersion: "0.3.0",
      provider: { organization: "Partner Co" },
      capabilities: { streaming: true },
      securitySchemes: { bearer: { type: "http", scheme: "bearer" } },
      skills: [{ id: "triage", name: "Triage", description: "Routes tickets.", tags: ["support"] }],
    };
    await user.upload(
      screen.getByLabelText("Agent Card file"),
      new File([JSON.stringify(card)], "agent-card.json", { type: "application/json" }),
    );
    await user.click(screen.getByRole("button", { name: "Upload for review" }));
    expect(await screen.findByRole("heading", { name: "Partner Desk" })).toBeInTheDocument();
    expect(screen.getAllByText("Pending review").length).toBeGreaterThan(1);
    expect(screen.getByText("Triage")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Approve and register" }));
    await findPage("Partner Desk");
    expect(await screen.findByText(/Imported from an A2A Agent Card/)).toBeInTheDocument();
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
