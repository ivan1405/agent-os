import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { api } from "@/lib/api/client";
import { db } from "@/mocks/db";
import { contractState, type Agent } from "@/mocks/data/state";
import { publishVersion, withAccess } from "@/mocks/handlers/registry";
import { API, errorResponse, guard } from "@/mocks/http";
import { server } from "@/mocks/node";
import { findPage, renderApp, signInAs } from "@/test/render";
import type { DuplicateClusterList, SimilarAgentList } from "./api";

describe("Registry", () => {
  it("groups visible agents across the catalog and filters by owner in cards and list", async () => {
    signInAs("ada@northwind.example");
    const { user } = renderApp("/registry?view=table&group=team");
    const finance = await screen.findByRole("region", { name: "Finance" });
    expect(within(finance).getByRole("link", { name: "Invoice Triage" })).toBeVisible();
    expect(within(finance).getByText(/\d+ agents?/)).toBeVisible();

    const owner = screen.getByLabelText(/^Owner/);
    await user.selectOptions(
      owner,
      await within(owner).findByRole("option", { name: "Ada Lovelace (you)" }),
    );
    const operations = await screen.findByRole("region", { name: "Operations" });
    expect(
      await within(operations).findByRole("link", { name: "Invoice Intake Triage" }),
    ).toBeVisible();
    expect(screen.queryByRole("region", { name: "Finance" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("radio", { name: "Cards" }));
    expect(within(operations).getByRole("list", { name: "Agents" })).toBeVisible();
  });

  it("opens similar agents from an administrator's possible duplicates panel", async () => {
    signInAs("ada@northwind.example");
    const { user } = renderApp("/registry");
    const panel = await screen.findByRole("region", { name: "Possible duplicates" });
    expect(await within(panel).findByText(/\d+% match/)).toBeVisible();
    expect(within(panel).getByText(/Shared capabilities/)).toBeVisible();
    await user.click(within(panel).getByRole("link", { name: "Invoice Triage" }));
    await findPage("Invoice Triage");
    const related = await screen.findByRole("region", { name: "Similar agents" });
    expect(
      await within(related).findByRole("link", { name: "Invoice Intake Triage" }),
    ).toBeVisible();
    expect(within(related).queryByRole("link", { name: "Invoice Triage" })).toBeNull();
  });

  it("does not show the duplicate panel to viewers", async () => {
    signInAs("alan@northwind.example");
    renderApp("/registry");
    await screen.findByRole("list", { name: "Agents" });
    expect(screen.queryByRole("region", { name: "Possible duplicates" })).toBeNull();
    expect(
      within(screen.getByRole("region", { name: "Catalog summary" })).queryByText(
        "Possible duplicates",
      ),
    ).toBeNull();
  });

  it("uses Registry visibility and retired exclusions in the similarity mock API", async () => {
    signInAs("grace@northwind.example");
    const state = contractState(db.tenants[db.session!.tenantId!]!);
    const invoice = state.agents.find((agent) => agent.name === "Invoice Triage")!;
    const intake = state.agents.find((agent) => agent.name === "Invoice Intake Triage")!;
    intake.visibility = "private";
    const search = () =>
      api<SimilarAgentList>(`${API}/registry/agents/similar`, {
        method: "POST",
        body: { name: invoice.name },
      });
    expect((await search()).items.map(({ agent }) => agent.id)).not.toContain(intake.id);
    await expect(api(`${API}/registry/agents/${intake.id}/similar`)).rejects.toMatchObject({
      status: 404,
    });

    state.agentGrants.set(intake.id, new Map([[db.session!.userId, "manage"]]));
    expect(
      (await search()).items.find(({ agent }) => agent.id === intake.id)?.agent.access?.manage,
    ).toBe(true);
    intake.lifecycle = "retired";
    expect((await search()).items.map(({ agent }) => agent.id)).not.toContain(intake.id);
    const result = await api<DuplicateClusterList>(`${API}/registry/duplicates`);
    expect(
      result.items.flatMap((cluster) => cluster.agents.map((agent) => agent.id)),
    ).not.toContain(intake.id);
  });

  it("warns about similar agents without preventing registration", async () => {
    signInAs("grace@northwind.example");
    const { user } = renderApp("/registry/new");
    await findPage("Register agent");
    await user.type(screen.getByLabelText(/^Name/), "Invoice Triage Helper");
    await user.type(
      screen.getByLabelText(/^Description/),
      "Classifies supplier invoices and flags purchase-order mismatches.",
    );
    expect(await screen.findByText("Check before you build")).toBeVisible();
    expect(
      within(screen.getByRole("list", { name: "Possible matches" })).getByRole("link", {
        name: "Invoice Triage",
      }),
    ).toBeVisible();
    await user.click(screen.getByRole("button", { name: "Register agent" }));
    await findPage("Invoice Triage Helper");
  });

  it("keeps the preflight warning out of the way when the check fails", async () => {
    let checked = false;
    server.use(
      http.post(`${API}/registry/agents/similar`, () => {
        checked = true;
        return errorResponse(500, "internal_error", "Similarity unavailable.");
      }),
    );
    signInAs("grace@northwind.example");
    const { user } = renderApp("/registry/new");
    await findPage("Register agent");
    await user.type(screen.getByLabelText(/^Name/), "Invoice Triage Helper");
    await waitFor(() => expect(checked).toBe(true));
    expect(screen.queryByText("Check before you build")).toBeNull();
    expect(screen.getByRole("button", { name: "Register agent" })).toBeEnabled();
  });

  it("lists agents with owners, status and cost", async () => {
    signInAs("ada@northwind.example");
    renderApp("/registry?view=table");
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
    const agents = await screen.findByRole("list", { name: "Agents" });
    await user.click(within(agents).getByRole("link", { name: "Invoice Triage" }));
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
    expect(await screen.findByRole("heading", { name: "AI assistants" })).toBeInTheDocument();
    const table = await screen.findByRole("region", { name: "Discovered coding tools" });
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
    const { user } = renderApp("/registry?view=table");
    await findPage("Registry");
    await user.click(screen.getByRole("tab", { name: "Native" }));
    expect(screen.queryByRole("heading", { name: "AI assistants" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "My agents" }));
    const discovered = await screen.findByRole("region", { name: "AI assistants" });
    await user.click(within(discovered).getByRole("button", { name: "Register Claude Code" }));
    expect(await screen.findByText(/Claude Code registered with you as owner/)).toBeInTheDocument();
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Register Claude Code" })).toBeNull(),
    );
    const agents = screen.getByRole("region", { name: "Agents" });
    expect(within(agents).queryByRole("link", { name: "Claude Code" })).not.toBeInTheDocument();
    const registered = await screen.findByRole("list", { name: "Registered AI assistants" });
    const link = within(registered).getByRole("link", { name: /Claude Code/ });
    expect(within(link).getByRole("img", { name: "Anthropic" })).toBeInTheDocument();
    await user.click(link);
    expect(
      await screen.findByRole("heading", { name: "Claude Code", level: 1 }),
    ).toBeInTheDocument();
    expect(screen.getAllByText(/Ada Lovelace/).length).toBeGreaterThan(0);
    expect(await screen.findByText(/^\$[0-9,.]+$/)).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: /publish .*marketplace/i }),
    ).not.toBeInTheDocument();
  });

  it("registers a synced cloud agent and shares its published version from My agents", async () => {
    const id = "90000000-0000-4000-8000-000000000001";
    const date = "2026-12-18T12:00:00Z";
    const cloud = {
      external_id: "agent_123",
      name: "Support helper",
      description: "Answers customer questions.",
      model: "gpt-5",
      updated_at: date,
    };
    let submitted: unknown;
    let visibility: Agent["visibility"] = "private";
    server.use(
      http.get(`${API}/ingestion/connections`, () =>
        HttpResponse.json({
          items: [
            {
              id: "90000000-0000-4000-8000-000000000002",
              kind: "openai",
              name: "Cloud account",
              organization: null,
              failure: null,
              created_at: date,
              last_sync_at: date,
              agents: [cloud],
            },
          ],
          next_cursor: null,
        }),
      ),
      http.post(`${API}/registry/agents/cloud`, async ({ request }) => {
        submitted = await request.json();
        const ctx = await guard("registry.agents.register");
        if (ctx instanceof Response) return ctx;
        const state = contractState(ctx.data);
        const agent: Agent = {
          id,
          tenant_id: state.tenantId,
          name: cloud.name,
          description: cloud.description,
          owner_id: ctx.userId,
          kind: "external",
          team: null,
          tags: [],
          capabilities: [],
          provider: "OpenAI",
          protocol: null,
          endpoint_url: null,
          visibility: "private",
          lifecycle: "active",
          execution: { mode: "external", endpoint_verified: false },
          provenance: {
            source: "manual",
            registered_by: ctx.userId,
            untrusted_fields: [],
            external_id: cloud.external_id,
          },
          latest_version: null,
          revision: 1,
          created_at: date,
          updated_at: date,
        };
        state.agents.push(agent);
        publishVersion(state, agent, {
          source: "manual",
          published_by: ctx.userId,
          model: { provider: "OpenAI", name: "gpt-5" },
          tools: [],
          capabilities: [],
        });
        return HttpResponse.json(withAccess(agent, ctx), { status: 201 });
      }),
      http.patch(`${API}/registry/agents/${id}`, async ({ request }) => {
        const ctx = await guard("registry.agents.manage");
        if (ctx instanceof Response) return ctx;
        const agent = contractState(ctx.data).agents.find((item) => item.id === id)!;
        const body = (await request.json()) as { visibility: Agent["visibility"] };
        agent.visibility = visibility = body.visibility;
        return HttpResponse.json(withAccess(agent, ctx));
      }),
    );
    signInAs("ada@northwind.example");
    const { user } = renderApp("/registry");
    await findPage("Registry");
    expect(screen.queryByRole("heading", { name: "Cloud agents" })).not.toBeInTheDocument();
    await user.click(screen.getByRole("tab", { name: "My agents" }));
    const panel = await screen.findByRole("region", { name: "Cloud agents" });
    expect(await within(panel).findByText("Support helper")).toBeInTheDocument();
    expect(within(panel).getByRole("img", { name: "OpenAI" })).toBeInTheDocument();
    expect(within(panel).queryByText("Cloud account")).not.toBeInTheDocument();
    await user.click(
      within(panel).getByRole("button", { name: "Register or open Support helper" }),
    );
    await findPage("Support helper");
    expect(submitted).toEqual({ ...cloud, provider: "openai" });
    const marketplace = within(await screen.findByRole("region", { name: "Marketplace" }));
    await user.click(await marketplace.findByRole("button", { name: "Publish to marketplace" }));
    expect(await marketplace.findByText("Listed")).toBeInTheDocument();
    await waitFor(() => expect(visibility).toBe("tenant"));
  });
});
