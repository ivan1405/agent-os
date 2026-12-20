import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it } from "vitest";
import { API } from "@/mocks/http";
import { server } from "@/mocks/node";
import { findPage, renderApp, signInAs } from "@/test/render";

const SESSION = {
  kind: "claude_code",
  project_key: "prj_a802282b96d039ee7303",
  project_label: "ledger",
  agent_id: null,
  mapping: "unmapped",
  ended_at: null,
  message_count: 4,
  tool_call_count: 1,
  tool_names: ["Read"],
  models: ["claude-sonnet-4-5"],
  revision: 1,
  source_ids: ["5e000000-0000-4000-8000-000000000001"],
};

const NO_TOKENS = {
  input_uncached: null,
  cache_read: null,
  cache_write: null,
  output: null,
  reasoning: null,
};

describe("Ingestion", () => {
  it("shows each imported session's tokens and estimated cost", async () => {
    server.use(
      http.get(`${API}/ingestion/sessions`, () =>
        HttpResponse.json({
          items: [
            {
              ...SESSION,
              id: "5c000000-0000-4000-8000-000000000001",
              session_id: "session-priced",
              started_at: "2026-12-18T09:00:00Z",
              usage_record_count: 3,
              tokens: {
                input_uncached: 20,
                cache_read: 500,
                cache_write: 620,
                output: 137,
                reasoning: null,
              },
            },
            {
              ...SESSION,
              id: "5c000000-0000-4000-8000-000000000002",
              session_id: "session-unpriced",
              started_at: "2026-12-17T09:00:00Z",
              usage_record_count: 1,
              tokens: {
                input_uncached: 6,
                cache_read: null,
                cache_write: null,
                output: 15,
                reasoning: null,
              },
            },
            {
              ...SESSION,
              id: "5c000000-0000-4000-8000-000000000003",
              session_id: "session-without-usage",
              started_at: "2026-12-16T09:00:00Z",
              usage_record_count: 0,
              tokens: {
                input_uncached: null,
                cache_read: null,
                cache_write: null,
                output: null,
                reasoning: null,
              },
            },
          ],
          next_cursor: null,
        }),
      ),
      http.get(`${API}/finops/breakdown`, ({ request }) => {
        const url = new URL(request.url);
        const group = (key: string, total: string | null) => ({
          key,
          records: 1,
          estimated_records: total ? 1 : 0,
          provider_reported_records: 0,
          missing_rate_records: total ? 0 : 1,
          missing_token_records: 0,
          costs: total
            ? [{ currency: "USD", estimated: total, provider_reported: "0", total }]
            : [],
          tokens: { input_uncached: 0, cache_read: 0, cache_write: 0, output: 0 },
        });
        return HttpResponse.json({
          window: { from: url.searchParams.get("from"), until: url.searchParams.get("until") },
          dimension: url.searchParams.get("dimension"),
          items:
            url.searchParams.get("dimension") === "session"
              ? [group("session-priced", "0.42"), group("session-unpriced", null)]
              : [],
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
    renderApp("/ingestion");
    await findPage("Ingestion");
    const table = await screen.findByRole("region", { name: "Imported sessions" });
    await within(table).findByText("$0.42");
    const rows = within(table).getAllByRole("row").slice(1);
    const tool = within(rows[0]!).getByRole("cell", { name: /Claude Code/ });
    expect(within(tool).getByRole("img", { name: "Anthropic" })).toBeInTheDocument();
    expect(
      rows.map((row) =>
        within(row)
          .getAllByRole("cell")
          .slice(-2)
          .map((cell) => cell.textContent),
      ),
    ).toEqual([
      ["1,277", "$0.42"],
      ["21", "Unpriced"],
      ["—", "—"],
    ]);
  });
  it("warns when no session folder from this machine is connected", async () => {
    server.use(
      http.get(`${API}/ingestion/roots`, () =>
        HttpResponse.json({
          items: [
            { name: "fixtures-claude-code", kind: "claude_code", fixtures: true, available: true },
            { name: "fixtures-codex", kind: "codex", fixtures: true, available: true },
          ],
        }),
      ),
    );
    signInAs("ada@northwind.example");
    renderApp("/ingestion");
    await findPage("Ingestion");
    expect(
      await screen.findByText(/No session folders from this machine are connected/),
    ).toHaveTextContent(
      "No session folders from this machine are connected to this organization, so only the built-in sample sessions are imported. make up connects ~/.claude/projects, ~/.codex/sessions and ~/.copilot/session-state when they exist, to your Local organization unless AGENTOS_SOURCE_TENANT names another organization.",
    );
  });

  it("does not warn once a session folder from this machine is connected", async () => {
    let served = 0;
    server.use(
      http.get(`${API}/ingestion/roots`, () => {
        served += 1;
        return HttpResponse.json({
          items: [
            { name: "fixtures-codex", kind: "codex", fixtures: true, available: true },
            { name: "claude-code", kind: "claude_code", fixtures: false, available: true },
          ],
        });
      }),
    );
    signInAs("ada@northwind.example");
    renderApp("/ingestion");
    await findPage("Ingestion");
    await screen.findByRole("region", { name: "Imported sessions" });
    await waitFor(() => expect(served).toBe(1));
    await screen.findAllByRole("button", { name: /^Import/ });
    expect(screen.queryByText(/No session folders from this machine/)).toBeNull();
  });

  it("lists my sessions by default, everyone's under All, each linking to its detail", async () => {
    const owners: (string | null)[] = [];
    server.use(
      http.get(`${API}/ingestion/sessions`, ({ request }) => {
        owners.push(new URL(request.url).searchParams.get("imported_by"));
        return HttpResponse.json({
          items: [
            {
              ...SESSION,
              kind: "codex",
              id: "5c000000-0000-4000-8000-000000000004",
              session_id: "session-codex",
              started_at: "2026-12-18T09:00:00Z",
              usage_record_count: 0,
              tokens: NO_TOKENS,
            },
          ],
          next_cursor: null,
        });
      }),
    );
    signInAs("ada@northwind.example");
    const { user } = renderApp("/ingestion");
    await findPage("Ingestion");
    const table = await screen.findByRole("region", { name: "Imported sessions" });
    const row = (await within(table).findAllByRole("row"))[1]!;
    expect(within(row).getAllByRole("cell")[1]).toHaveTextContent("Codex");
    expect(within(row).getByRole("link", { name: /Dec 18, 2026/ })).toHaveAttribute(
      "href",
      "/ingestion/sessions/5c000000-0000-4000-8000-000000000004",
    );
    expect(owners).toEqual(["me"]);
    expect(screen.getByRole("radio", { name: "Mine" })).toHaveAttribute("aria-checked", "true");
    await user.click(screen.getByRole("radio", { name: "All" }));
    await waitFor(() => expect(owners).toEqual(["me", null]));
  });

  it("shows one session's platform, project, models, tools, tokens and cost", async () => {
    server.use(
      http.get(`${API}/ingestion/sessions/:id`, ({ params }) =>
        HttpResponse.json({
          ...SESSION,
          id: params.id,
          session_id: "session-priced",
          started_at: "2026-12-18T09:00:00Z",
          usage_record_count: 3,
          imported_by: "a1000000-0000-4000-8000-000000000001",
          tool_names: ["Read", "Edit"],
          tokens: {
            input_uncached: 20,
            cache_read: 500,
            cache_write: 620,
            output: 137,
            reasoning: null,
          },
        }),
      ),
      http.get(`${API}/finops/breakdown`, ({ request }) => {
        const url = new URL(request.url);
        return HttpResponse.json({
          window: { from: url.searchParams.get("from"), until: url.searchParams.get("until") },
          dimension: "session",
          items: [
            {
              key: "session-priced",
              records: 3,
              estimated_records: 3,
              provider_reported_records: 0,
              missing_rate_records: 0,
              missing_token_records: 0,
              costs: [
                { currency: "USD", estimated: "0.42", provider_reported: "0", total: "0.42" },
              ],
              tokens: { input_uncached: 20, cache_read: 500, cache_write: 620, output: 137 },
            },
          ],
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
    renderApp("/ingestion/sessions/5c000000-0000-4000-8000-000000000001");
    await findPage("ledger");
    const summary = screen.getByRole("region", { name: "Session" });
    expect(within(summary).getByText("Claude Code")).toBeInTheDocument();
    expect(within(summary).getByText("claude-sonnet-4-5")).toBeInTheDocument();
    expect(within(summary).getByText("Edit")).toBeInTheDocument();
    expect(within(summary).getAllByText("Unmapped")).toHaveLength(2);
    const usage = screen.getByRole("region", { name: "Tokens and cost" });
    await within(usage).findByText("$0.42");
    expect(
      within(usage)
        .getAllByRole("row")
        .slice(1)
        .map((r) => r.textContent),
    ).toEqual([
      "Input (uncached)20",
      "Cache read500",
      "Cache write620",
      "Output137",
      "ReasoningNot reported",
      "Total1,277",
      "Estimated cost$0.42",
    ]);
    // Project name links to its project detail page.
    const projectLink = within(summary).getByRole("link", { name: "ledger" });
    expect(projectLink).toHaveAttribute("href", "/ingestion/projects/prj_a802282b96d039ee7303");
  });

  it("shows project detail with repository metadata, sessions, and preserves alias when mapping changes", async () => {
    const projectKey = "prj_a802282b96d039ee7303";
    let storedAlias: string | null = null;
    let storedAgentId: string | null = null;
    const mappingPayloads: Array<Record<string, unknown>> = [];

    server.use(
      http.get(`${API}/ingestion/projects/${projectKey}`, () =>
        HttpResponse.json({
          project_key: projectKey,
          kind: "claude_code",
          label: "ivan1405/agent-os",
          alias: storedAlias,
          repository: "ivan1405/agent-os",
          remote_host: "github.com",
          branch: "feat/projects",
          agent_id: storedAgentId,
          session_count: 1,
          message_count: 4,
          tool_call_count: 1,
          usage_record_count: 3,
          tool_names: ["Read"],
          models: ["claude-sonnet-4-5"],
          tokens: {
            input_uncached: 20,
            cache_read: 500,
            cache_write: 620,
            output: 137,
            reasoning: null,
          },
          first_seen_at: "2026-12-18T09:00:00Z",
          last_seen_at: "2026-12-18T09:30:00Z",
          session_ids: ["session-priced"],
        }),
      ),
      http.get(`${API}/ingestion/sessions`, ({ request }) => {
        const url = new URL(request.url);
        expect(url.searchParams.get("project_key")).toBe(projectKey);
        return HttpResponse.json({
          items: [
            {
              ...SESSION,
              id: "5c000000-0000-4000-8000-000000000001",
              session_id: "session-priced",
              project_key: projectKey,
              project_label: storedAlias ?? "ivan1405/agent-os",
              started_at: "2026-12-18T09:00:00Z",
              usage_record_count: 3,
              tokens: {
                input_uncached: 20,
                cache_read: 500,
                cache_write: 620,
                output: 137,
                reasoning: null,
              },
            },
          ],
          next_cursor: null,
        });
      }),
      http.put(`${API}/ingestion/projects/${projectKey}/mapping`, async ({ request }) => {
        const body = (await request.json()) as {
          agent_id?: string | null;
          alias?: string | null;
        };
        mappingPayloads.push(body);
        if ("alias" in body) storedAlias = body.alias ?? null;
        if ("agent_id" in body) storedAgentId = body.agent_id ?? null;
        return HttpResponse.json({
          project_key: projectKey,
          kind: "claude_code",
          label: "ivan1405/agent-os",
          alias: storedAlias,
          repository: "ivan1405/agent-os",
          remote_host: "github.com",
          branch: "feat/projects",
          agent_id: storedAgentId,
          session_count: 1,
        });
      }),
    );

    signInAs("ada@northwind.example");
    const { user } = renderApp(`/ingestion/projects/${projectKey}`);
    await findPage("ivan1405/agent-os");

    const summary = screen.getByRole("region", { name: "Project" });
    expect(within(summary).getByText("github.com/ivan1405/agent-os")).toBeInTheDocument();
    expect(within(summary).getByText("feat/projects")).toBeInTheDocument();
    expect(within(summary).getByText("Claude Code")).toBeInTheDocument();

    const sessionsPanel = screen.getByRole("region", { name: "Sessions" });
    const sessionLink = await within(sessionsPanel).findByRole("link", { name: "session-priced" });
    expect(sessionLink).toHaveAttribute(
      "href",
      "/ingestion/sessions/5c000000-0000-4000-8000-000000000001",
    );

    // Edit alias and save.
    const aliasInput = within(summary).getByLabelText("Project alias");
    await user.type(aliasInput, "Core Platform");
    await user.click(within(summary).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(storedAlias).toBe("Core Platform"));
    expect(mappingPayloads[0]).toEqual({ alias: "Core Platform" });

    // Changing agent mapping sends only agent_id, preserving alias.
    const agentSelect = within(summary).getByLabelText("Agent for Core Platform");
    const firstOption = within(agentSelect)
      .getAllByRole("option")
      .find((opt) => (opt as HTMLOptionElement).value !== "") as HTMLOptionElement;
    await user.selectOptions(agentSelect, firstOption.value);
    await waitFor(() => expect(storedAgentId).toBe(firstOption.value));
    expect(mappingPayloads[1]).toEqual({ agent_id: firstOption.value });
    expect(storedAlias).toBe("Core Platform");
  });
});
