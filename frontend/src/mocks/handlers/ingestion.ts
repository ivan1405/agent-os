import { http, HttpResponse } from "msw";
import { errorResponse, freshness, guard, paginate, API } from "../http";
import type { TenantData } from "../data/seed";

function advance(data: TenantData) {
  for (const source of data.sources) {
    if (source.status !== "syncing" || !source.progress) continue;
    source.progress.processed = Math.min(source.progress.total, source.progress.processed + 30);
    if (source.progress.processed >= source.progress.total) {
      source.counts.sessions += 4;
      source.counts.messages += 180;
      source.counts.usage_records += 4;
      source.status = "idle";
      source.progress = null;
      source.last_sync_at = new Date().toISOString();
    }
  }
}

export const ingestionHandlers = [
  http.get(`${API}/ingestion/sources`, async () => {
    const ctx = await guard("ingestion.sources.read");
    if (ctx instanceof Response) return ctx;
    advance(ctx.data);
    return HttpResponse.json({ items: ctx.data.sources, freshness: freshness() });
  }),
  http.post(`${API}/ingestion/sources/:id/sync`, async ({ params }) => {
    const ctx = await guard("ingestion.imports.run");
    if (ctx instanceof Response) return ctx;
    const source = ctx.data.sources.find((s) => s.id === params.id);
    if (!source) return errorResponse(404, "not_found", "Source not found.");
    if (source.status === "syncing")
      return errorResponse(409, "conflict", "A sync is already running for this source.");
    source.status = "syncing";
    source.progress = { processed: 0, total: 120 };
    return HttpResponse.json(source, { status: 202 });
  }),
  http.post(`${API}/ingestion/sources/:id/errors/:errorId/retry`, async ({ params }) => {
    const ctx = await guard("ingestion.imports.run");
    if (ctx instanceof Response) return ctx;
    const source = ctx.data.sources.find((s) => s.id === params.id);
    const error = source?.errors.find((e) => e.id === params.errorId);
    if (!source || !error) return errorResponse(404, "not_found", "Error not found.");
    if (!error.retryable)
      return errorResponse(412, "precondition_failed", "This error cannot be retried.");
    if (error.code === "unsupported_schema") {
      return errorResponse(
        422,
        "validation_failed",
        "Still unsupported: this parser revision cannot read schema version 3.",
      );
    }
    source.errors = source.errors.filter((e) => e.id !== error.id);
    source.counts.sessions += 1;
    source.counts.skipped = Math.max(0, source.counts.skipped - 1);
    return HttpResponse.json(source);
  }),
  http.get(`${API}/ingestion/sessions`, async ({ request }) => {
    const ctx = await guard("ingestion.sources.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const source = url.searchParams.get("source");
    const items = ctx.data.sessions.filter((s) => !source || s.source === source);
    return HttpResponse.json({ ...paginate(items, url, 10), total: items.length });
  }),
];
