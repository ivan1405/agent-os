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
});
