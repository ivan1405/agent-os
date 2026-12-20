import { screen, waitFor, within } from "@testing-library/react";
import { http, HttpResponse } from "msw";
import { describe, expect, it, vi } from "vitest";
import { DEV_TENANTS, DEV_USERS } from "@/features/identity/devAccounts";
import { computeCapabilities } from "@/mocks/capabilities";
import { agentSummaryOf, contractState } from "@/mocks/data/state";
import { db, tenantData } from "@/mocks/db";
import { API, errorResponse } from "@/mocks/http";
import { server } from "@/mocks/node";
import { findPage, renderApp, signInAs } from "@/test/render";

const tenantId = DEV_TENANTS[0].id;

function ownedAgentFixture() {
  const state = contractState(tenantData(tenantId));
  const agent = state.agents.find((item) => item.name === "Invoice Triage")!;
  agent.owner_id = DEV_USERS[0]!.id;
  agent.visibility = "private";
  state.listings = state.listings.filter((listing) => listing.agent_id !== agent.id);
  return { agent, state };
}

describe("Marketplace sharing from My agents", () => {
  it.each(["table", "cards"])("shares directly from the %s view", async (view) => {
    const { agent, state } = ownedAgentFixture();
    signInAs("ada@northwind.example");
    const { user } = renderApp(`/registry?tab=mine&view=${view}`);
    const action = await screen.findByRole("button", {
      name: "Share Invoice Triage to marketplace",
    });
    await waitFor(() => expect(action).toBeEnabled());
    await user.click(action);
    await waitFor(() => {
      expect(state.listings.find((item) => item.agent_id === agent.id)?.status).toBe("published");
      expect(state.agents.find((item) => item.id === agent.id)?.visibility).toBe("tenant");
      expect(
        screen.queryByRole("button", { name: "Share Invoice Triage to marketplace" }),
      ).not.toBeInTheDocument();
    });
  });

  it("leaves visibility unchanged when approval denies sharing", async () => {
    const { agent, state } = ownedAgentFixture();
    server.use(
      http.post(`${API}/marketplace/listings`, () =>
        errorResponse(403, "forbidden", "Approval missing.", [
          { field: "approval", issue: "approval_required" },
        ]),
      ),
    );
    signInAs("ada@northwind.example");
    const { user } = renderApp("/registry?tab=mine&view=cards");
    const action = await screen.findByRole("button", {
      name: "Share Invoice Triage to marketplace",
    });
    await waitFor(() => expect(action).toBeEnabled());
    await user.click(action);
    expect(await screen.findByText("Approval needed to list v3.")).toBeVisible();
    expect(state.agents.find((item) => item.id === agent.id)?.visibility).toBe("private");
    expect(state.listings.some((item) => item.agent_id === agent.id)).toBe(false);
  });
});

describe("Marketplace sharing from the agent detail", () => {
  it("shares the owned agent and withdraws the listing without changing its visibility again", async () => {
    const { agent, state } = ownedAgentFixture();
    const visibilityWrites = vi.fn();
    server.use(
      http.get(`${API}/marketplace/agents`, ({ request }) => {
        if (!new URL(request.url).searchParams.get("cursor")) {
          return HttpResponse.json({ items: [], next_cursor: "next-page" });
        }
        const listing = state.listings.find((item) => item.agent_id === agent.id);
        return HttpResponse.json({
          items: [
            {
              ...agentSummaryOf(agent),
              latest_version: 3,
              listing: listing
                ? { id: listing.id, status: listing.status, category: listing.category }
                : null,
            },
          ],
          next_cursor: null,
        });
      }),
      http.patch(`${API}/registry/agents/${agent.id}`, async ({ request }) => {
        visibilityWrites(await request.json(), request.headers.get("If-Match"));
        expect(state.listings.find((item) => item.agent_id === agent.id)?.status).toBe("published");
        agent.visibility = "tenant";
        agent.revision += 1;
        return HttpResponse.json(agent);
      }),
    );
    signInAs("ada@northwind.example");
    const { user } = renderApp(`/registry/${agent.id}`);
    const panel = within(await screen.findByRole("region", { name: "Marketplace" }));

    expect(await panel.findByText("Not listed")).toBeInTheDocument();
    await user.click(panel.getByRole("button", { name: "Share to marketplace" }));
    await waitFor(() => expect(screen.getByText(/Whole tenant|Whole organization/i)).toBeVisible());
    expect(visibilityWrites).toHaveBeenCalledWith({ visibility: "tenant" }, '"1"');
    expect(panel.getByText("Published")).toBeInTheDocument();
    expect(panel.queryByRole("button", { name: "Share to marketplace" })).not.toBeInTheDocument();

    await user.click(panel.getByRole("button", { name: "Withdraw" }));
    expect(await panel.findByText("Withdrawn")).toBeInTheDocument();
    expect(panel.queryByRole("button", { name: "Withdraw" })).not.toBeInTheDocument();
    await waitFor(() =>
      expect(panel.getByRole("button", { name: "Share to marketplace" })).toBeEnabled(),
    );
    expect(visibilityWrites).toHaveBeenCalledTimes(1);
  });

  it("links to the approval flow without widening visibility when governance denies listing", async () => {
    const { agent } = ownedAgentFixture();
    const visibilityWrites = vi.fn();
    server.use(
      http.post(`${API}/marketplace/listings`, () =>
        errorResponse(403, "forbidden", "This version has no approval to be listed.", [
          { field: "approval", issue: "approval_required" },
        ]),
      ),
      http.patch(`${API}/registry/agents/${agent.id}`, () => {
        visibilityWrites();
        return errorResponse(500, "internal_error", "Unexpected visibility update.");
      }),
    );
    signInAs("ada@northwind.example");
    const { user } = renderApp(`/registry/${agent.id}`);
    const panel = within(await screen.findByRole("region", { name: "Marketplace" }));

    await user.click(await panel.findByRole("button", { name: "Share to marketplace" }));
    expect(await panel.findByText("Approval needed to list v3.")).toBeVisible();
    expect(panel.getByText("Not listed")).toBeVisible();
    expect(visibilityWrites).not.toHaveBeenCalled();
    await user.click(panel.getByRole("link", { name: "Go to Approvals" }));
    await findPage("Approvals");
    expect(screen.getByRole("button", { name: "Request approval" })).toBeVisible();
  });

  it("does not offer listing actions to someone who does not own the agent", async () => {
    const { agent } = ownedAgentFixture();
    agent.visibility = "tenant";
    signInAs("grace@northwind.example");
    renderApp(`/registry/${agent.id}`);
    await findPage("Invoice Triage");
    expect(screen.queryByRole("button", { name: "Share to marketplace" })).not.toBeInTheDocument();
  });

  it("shows listing state but no share action to an owner who lacks marketplace write", async () => {
    const { agent } = ownedAgentFixture();
    signInAs("ada@northwind.example");
    const caps = computeCapabilities(db.session!.userId, tenantId);
    const marketplace = caps.modules.find((module) => module.id === "marketplace")!;
    marketplace.actions = ["marketplace.listings.read"];
    server.use(http.get(`${API}/me/capabilities`, () => HttpResponse.json(caps)));
    renderApp(`/registry/${agent.id}`);
    const panel = within(await screen.findByRole("region", { name: "Marketplace" }));
    expect(await panel.findByText("Not listed")).toBeVisible();
    expect(panel.queryByRole("button", { name: "Share to marketplace" })).not.toBeInTheDocument();
  });

  it("requires a published version before the agent can be shared", async () => {
    const { agent } = ownedAgentFixture();
    agent.latest_version = null;
    signInAs("ada@northwind.example");
    renderApp(`/registry/${agent.id}`);
    const panel = within(await screen.findByRole("region", { name: "Marketplace" }));
    expect(await panel.findByText(/Publish an agent version before sharing/)).toBeVisible();
    expect(panel.getByRole("button", { name: "Share to marketplace" })).toBeDisabled();
  });
});
