import { http, HttpResponse } from "msw";
import type { marketplace } from "@/lib/api/generated";
import { roleIn } from "../capabilities";
import {
  agentSummaryOf,
  contractState,
  listingOf,
  offeredVersionOf,
  type ContractState,
  type Listing,
} from "../data/state";
import { errorResponse, guard, matches, paginate, API } from "../http";
import { invalid } from "./registry";

type M = marketplace.components["schemas"];

export const CATEGORIES: M["Category"][] = [
  "productivity",
  "finance",
  "engineering",
  "sales",
  "support",
  "legal",
  "operations",
  "data",
  "other",
];

/** Listings carry the agent as it is now, not as it was when listed. */
function current(state: ContractState, listing: Listing): Listing {
  const agent = state.agents.find((a) => a.id === listing.agent_id);
  return agent ? { ...listing, agent: agentSummaryOf(agent) } : listing;
}

export const marketplaceHandlers = [
  http.get(`${API}/marketplace/listings`, async ({ request }) => {
    const ctx = await guard("marketplace.listings.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const q = (key: string) => url.searchParams.get(key);
    const state = contractState(ctx.data);
    const items = state.listings
      .map((l) => current(state, l))
      .filter(
        (l) =>
          l.status === "published" &&
          matches(`${l.agent.name} ${l.agent.description} ${l.agent.tags.join(" ")}`, q("q")) &&
          (!q("team") || l.agent.team === q("team")) &&
          (!q("category") || l.category === q("category")) &&
          (!q("provider") || l.agent.provider === q("provider")) &&
          (!q("kind") || l.agent.kind === q("kind")),
      )
      .sort((a, b) => a.agent.name.localeCompare(b.agent.name));
    return HttpResponse.json(paginate(items, url, 12));
  }),

  http.get(`${API}/marketplace/listings/:id`, async ({ params }) => {
    const ctx = await guard("marketplace.listings.read");
    if (ctx instanceof Response) return ctx;
    const state = contractState(ctx.data);
    const listing = state.listings.find((l) => l.id === params.id);
    if (!listing) return errorResponse(404, "not_found", "Listing not found.");
    const detail: M["ListingDetail"] = {
      ...current(state, listing),
      can_manage: roleIn(ctx.userId, ctx.tenantId) !== "viewer",
      versions: (state.versions.get(listing.agent_id) ?? []).map(offeredVersionOf),
    };
    return HttpResponse.json(detail);
  }),

  http.get(`${API}/marketplace/agents`, async ({ request }) => {
    const ctx = await guard("marketplace.listings.manage");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const state = contractState(ctx.data);
    const items: M["ListableAgent"][] = state.agents
      .filter((a) => a.lifecycle !== "retired" && matches(a.name, url.searchParams.get("q")))
      .sort((a, b) => a.name.localeCompare(b.name))
      .map((a) => {
        const listing = state.listings.find((l) => l.agent_id === a.id);
        return {
          ...agentSummaryOf(a),
          latest_version: a.latest_version,
          listing: listing
            ? { id: listing.id, category: listing.category, status: listing.status }
            : null,
        };
      });
    return HttpResponse.json(paginate(items, url, 100));
  }),

  http.post(`${API}/marketplace/listings`, async ({ request }) => {
    const ctx = await guard("marketplace.listings.manage");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as Partial<M["PublishListingRequest"]>;
    if (!body.category || !CATEGORIES.includes(body.category))
      return invalid([{ field: "category", issue: "Choose a category." }]);
    const state = contractState(ctx.data);
    const agent = state.agents.find((a) => a.id === body.agent_id);
    if (!agent) return errorResponse(404, "not_found", "Agent not found.");
    const versions = state.versions.get(agent.id) ?? [];
    const offered = body.version
      ? versions.find((v) => v.version === body.version)
      : versions.find((v) => v.status === "published");
    if (agent.lifecycle !== "active" || !offered || offered.status !== "published")
      return errorResponse(409, "conflict", "Publish an active version before listing this agent.");
    const existing = state.listings.find((l) => l.agent_id === agent.id);
    const fresh = listingOf(
      agent,
      offered,
      body.category,
      ctx.userId,
      new Date().toISOString(),
      body.version ?? null,
    );
    if (existing) {
      Object.assign(existing, { ...fresh, id: existing.id });
      return HttpResponse.json(existing);
    }
    state.listings.push(fresh);
    return HttpResponse.json(fresh, { status: 201 });
  }),

  http.post(`${API}/marketplace/listings/:id/withdraw`, async ({ params }) => {
    const ctx = await guard("marketplace.listings.manage");
    if (ctx instanceof Response) return ctx;
    const state = contractState(ctx.data);
    const listing = state.listings.find((l) => l.id === params.id);
    if (!listing) return errorResponse(404, "not_found", "Listing not found.");
    Object.assign(listing, {
      status: "withdrawn",
      available: false,
      withdrawn_at: new Date().toISOString(),
      withdrawal_reason: "manual",
    });
    return HttpResponse.json(current(state, listing));
  }),

  http.post(`${API}/marketplace/listings/:id/launch`, async ({ params, request }) => {
    const ctx = await guard("marketplace.listings.launch");
    if (ctx instanceof Response) return ctx;
    const state = contractState(ctx.data);
    const listing = state.listings.find((l) => l.id === params.id);
    const agent = state.agents.find((a) => a.id === listing?.agent_id);
    if (!listing || !agent || listing.status !== "published")
      return errorResponse(404, "not_found", "Listing not found.");
    const body = (await request.json().catch(() => ({}))) as M["LaunchRequest"];
    const wanted = body.version ?? listing.pinned_version ?? agent.latest_version;
    const version = state.versions.get(agent.id)?.find((v) => v.version === wanted);
    if (!version || version.status !== "published")
      return errorResponse(409, "conflict", "That version can't be launched.");
    const handoff: M["LaunchHandoff"] = {
      agent_id: agent.id,
      authorized_at: new Date().toISOString(),
      digest: version.digest,
      kind: agent.kind,
      listing_id: listing.id,
      tenant_id: state.tenantId,
      version: version.version,
      target:
        agent.kind === "native"
          ? { mode: "hosted", module: "runtime", endpoint_url: null, protocol: null }
          : {
              mode: "external",
              module: null,
              endpoint_url: agent.endpoint_url,
              protocol: agent.protocol,
            },
    };
    return HttpResponse.json(handoff);
  }),
];
