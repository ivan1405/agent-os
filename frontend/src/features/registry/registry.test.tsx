import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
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
    const invoice = within(table).getByRole("row", { name: /Invoice Triage/ });
    expect(within(invoice).getByText("Invoice Triage")).toBeInTheDocument();
    expect(within(invoice).getByRole("img", { name: "Parser" })).toBeInTheDocument();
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
    expect(screen.getByRole("img", { name: "Parser" })).toBeInTheDocument();
    expect(await screen.findByRole("region", { name: "Evaluation runs" })).toBeInTheDocument();
  });

  it("lists coding agents found in imported sessions with sessions, tokens and cost", async () => {
    const unmapped = [
      { id: "5e000000-0000-4000-8000-000000000001", agent_id: null, simulated: false },
    ];
    const tokens = (input: number | null, output: number | null) => ({
      input_uncached: input,
      cache_read: input === null ? null : 200,
      cache_write: input === null ? null : 300,
      output,
      reasoning: null,
    });
    const tool = {
      agent_id: null,
      mapped_session_count: 0,
      project_count: 1,
      first_active_at: "2026-11-02T09:00:00Z",
      last_active_at: "2026-11-03T14:20:04Z",
    };
    server.use(
      http.get(`${API}/ingestion/tools`, () =>
        HttpResponse.json({
          items: [
            {
              ...tool,
              kind: "claude_code",
              sources: unmapped,
              session_count: 3,
              models: ["claude-sonnet-4-5"],
              tokens: tokens(1000, 250),
            },
            {
              ...tool,
              kind: "copilot",
              sources: [
                { ...unmapped[0], id: "5e000000-0000-4000-8000-000000000002", simulated: true },
              ],
              session_count: 2,
              models: [],
              tokens: tokens(null, null),
            },
            {
              ...tool,
              kind: "codex",
              agent_id: "7a1b2c3d-0000-4000-8000-00000000000a",
              sources: [
                {
                  id: "5e000000-0000-4000-8000-000000000003",
                  agent_id: "7a1b2c3d-0000-4000-8000-00000000000a",
                  simulated: false,
                },
              ],
              session_count: 9,
              mapped_session_count: 9,
              models: ["gpt-5"],
              tokens: tokens(5, 5),
            },
          ],
        }),
      ),
      http.get(`${API}/finops/breakdown`, ({ request }) => {
        const dimension = new URL(request.url).searchParams.get("dimension");
        const group = (key: string, priced: boolean) => ({
          key,
          records: 2,
          estimated_records: priced ? 2 : 0,
          provider_reported_records: 0,
          missing_rate_records: priced ? 0 : 2,
          missing_token_records: 0,
          costs: priced
            ? [{ currency: "USD", estimated: "1.25", provider_reported: "0", total: "1.25" }]
            : [],
          tokens: { input_uncached: 1000, cache_read: 200, cache_write: 300, output: 250 },
        });
        return HttpResponse.json({
          window: { from: "2026-11-02T00:00:00Z", until: "2026-12-20T00:00:00Z" },
          dimension,
          items:
            dimension === "source" ? [group("claude_code", true), group("copilot", false)] : [],
          freshness: {
            as_of: "2026-12-19T12:00:00Z",
            consumer_last_seen_at: null,
            last_received_at: null,
            missing_sources: [],
            partial: false,
            skipped_days_pending: 0,
          },
          notice: "Estimated.",
        });
      }),
    );
    signInAs("ada@northwind.example");
    renderApp("/registry");
    await findPage("Registry");
    expect(await screen.findByRole("heading", { name: "Discovered agents" })).toBeInTheDocument();
    const table = await screen.findByRole("region", { name: "Discovered coding agents" });
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    const claude = within(rows[0]!).getAllByRole("cell");
    expect(within(claude[0]!).getByRole("img", { name: "Anthropic" })).toBeInTheDocument();
    expect(within(claude[0]!).getByText("Claude Code")).toBeInTheDocument();
    expect(within(claude[0]!).getByText("claude-sonnet-4-5")).toBeInTheDocument();
    expect([claude[1]!.textContent, claude[3]!.textContent, claude[4]!.textContent]).toEqual([
      "3",
      "1,750",
      "$1.25",
    ]);
    const copilot = within(rows[1]!).getAllByRole("cell");
    expect(within(copilot[0]!).getByRole("img", { name: "Microsoft" })).toBeInTheDocument();
    expect(within(copilot[0]!).getByText("Copilot CLI")).toBeInTheDocument();
    expect(within(copilot[0]!).getByText("Sample data")).toBeInTheDocument();
    expect(within(copilot[0]!).getByText("No model reported")).toBeInTheDocument();
    expect([copilot[1]!.textContent, copilot[3]!.textContent, copilot[4]!.textContent]).toEqual([
      "2",
      "Not reported",
      "Unpriced",
    ]);
  });

  it("registers a discovered coding agent with the caller as owner and attributes its cost", async () => {
    signInAs("ada@northwind.example");
    const { user } = renderApp("/registry");
    await findPage("Registry");
    await user.click(screen.getByRole("tab", { name: "Native" }));
    expect(screen.queryByRole("heading", { name: "Discovered agents" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "My agents" }));
    const discovered = await screen.findByRole("region", { name: "Discovered agents" });
    await user.click(within(discovered).getByRole("button", { name: "Register Claude Code" }));
    expect(await screen.findByText(/Claude Code registered with you as owner/)).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Register Claude Code" })).toBeNull(),
    );
    const ownerAndCost = async () => {
      const agents = screen.getByRole("region", { name: "Agents" });
      const row = within(agents).getByRole("link", { name: "Claude Code" }).closest("tr")!;
      const cells = within(row).getAllByRole("cell");
      return [cells[2]!.textContent, cells.at(-1)!.textContent];
    };
    await waitFor(async () => {
      const [owner, cost] = await ownerAndCost();
      expect(owner).toContain("Ada Lovelace");
      expect(cost).toMatch(/^\$[0-9,.]+$/);
    });
    const registered = within(screen.getByRole("region", { name: "Agents" })).getByRole("row", {
      name: /Claude Code/,
    });
    expect(within(registered).getByRole("img", { name: "Anthropic" })).toBeInTheDocument();
  });

  it("registers a remote connection without treating its aggregate usage as sessions", async () => {
    const connectionId = "90000000-0000-4000-8000-000000000001";
    let mappedAgent: string | null = null;
    server.use(
      http.get(`${API}/ingestion/tools`, () =>
        HttpResponse.json({
          items: [
            {
              kind: "openai",
              connection_name: "API activity",
              agent_id: mappedAgent,
              sources: [{ id: connectionId, agent_id: mappedAgent, simulated: false }],
              session_count: 0,
              mapped_session_count: 0,
              project_count: 0,
              first_active_at: null,
              last_active_at: null,
              models: ["gpt-5"],
              tokens: {
                input_uncached: null,
                cache_read: null,
                cache_write: null,
                output: null,
                reasoning: null,
              },
            },
          ],
        }),
      ),
      http.patch(`${API}/ingestion/sources/${connectionId}`, async ({ request }) => {
        const body = (await request.json()) as { agent_id: string };
        mappedAgent = body.agent_id;
        return HttpResponse.json({ id: connectionId, agent_id: mappedAgent });
      }),
    );
    signInAs("ada@northwind.example");
    const { user } = renderApp("/registry");
    await findPage("Registry");
    const panel = await screen.findByRole("region", { name: "Discovered agents" });
    expect(within(panel).getByRole("img", { name: "OpenAI" })).toBeInTheDocument();
    expect(within(panel).getByRole("link", { name: "Account reports" })).toHaveAttribute(
      "href",
      "/ingestion",
    );
    await user.click(within(panel).getByRole("button", { name: "Register API activity" }));
    expect(
      await screen.findByText("API activity registered with you as owner."),
    ).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Register API activity" })).toBeNull(),
    );
    expect(mappedAgent).toMatch(/^[\da-f-]{36}$/);
    const agents = screen.getByRole("region", { name: "Agents" });
    expect(await within(agents).findByRole("link", { name: "API activity" })).toHaveAttribute(
      "href",
      `/registry/${mappedAgent}`,
    );
  });
});
