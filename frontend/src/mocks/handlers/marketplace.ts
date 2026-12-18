import { http, HttpResponse } from "msw";
import { errorResponse, guard, matches, paginate, API } from "../http";

export const marketplaceHandlers = [
  http.get(`${API}/marketplace/categories`, async () => {
    const ctx = await guard("marketplace.listings.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json({
      items: [...new Set(ctx.data.listings.map((l) => l.category))].sort(),
    });
  }),
  http.get(`${API}/marketplace/listings`, async ({ request }) => {
    const ctx = await guard("marketplace.listings.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const q = url.searchParams.get("q");
    const category = url.searchParams.get("category");
    const items = ctx.data.listings.filter(
      (l) =>
        matches(`${l.name} ${l.summary} ${l.publisher}`, q) &&
        (!category || l.category === category),
    );
    return HttpResponse.json(paginate(items, url, 12));
  }),
  http.post(`${API}/marketplace/listings/:id/install`, async ({ params }) => {
    const ctx = await guard("marketplace.listings.launch");
    if (ctx instanceof Response) return ctx;
    const listing = ctx.data.listings.find((l) => l.id === params.id);
    if (!listing) return errorResponse(404, "not_found", "Listing not found.");
    if (listing.installed)
      return errorResponse(409, "conflict", "Already installed in this tenant.");
    listing.installed = true;
    listing.installs += 1;
    if (!ctx.data.agents.some((a) => a.id === listing.agent_id)) {
      const now = new Date().toISOString();
      const me = ctx.data.members.find((m) => m.user_id === ctx.userId);
      ctx.data.agents.unshift({
        id: listing.agent_id,
        name: listing.name,
        description: listing.summary,
        source: "partner",
        protocol: null,
        status: "in_review",
        owner: { id: ctx.userId, name: me?.name ?? "You", team: listing.category },
        latest_version: listing.version,
        provider: null,
        channels: [],
        tags: [listing.category.toLowerCase()],
        usage_30d: null,
        updated_at: now,
        created_at: now,
        endpoint_url: null,
        card_url: null,
        skills: [],
        tools: [],
        versions: [
          {
            version: listing.version,
            digest: "sha256:marketplace",
            status: "published",
            published_at: now,
            published_by: listing.publisher,
            notes: "Installed from the marketplace.",
          },
        ],
        approvals: [],
        draft_id: null,
      });
    }
    return HttpResponse.json(listing);
  }),
];
