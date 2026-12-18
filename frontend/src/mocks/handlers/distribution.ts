import { http, HttpResponse } from "msw";
import { requestApproval, versionNumber } from "../data/governance";
import { errorResponse, guard, API } from "../http";

export const distributionHandlers = [
  http.get(`${API}/channels`, async () => {
    const ctx = await guard("distribution.channel.read");
    if (ctx instanceof Response) return ctx;
    const items = ctx.data.channels.map(
      ({ setup: _s, publications_list: list, mcp: _m, ...c }) => ({
        ...c,
        publications: list.length,
      }),
    );
    return HttpResponse.json({ items });
  }),
  http.get(`${API}/channels/:id`, async ({ params }) => {
    const ctx = await guard("distribution.channel.read");
    if (ctx instanceof Response) return ctx;
    const channel = ctx.data.channels.find((c) => c.id === params.id);
    if (!channel) return errorResponse(404, "not_found", "Channel not found.");
    return HttpResponse.json({ ...channel, publications: channel.publications_list.length });
  }),
  http.post(`${API}/channels/:id/publications`, async ({ params, request }) => {
    const ctx = await guard("distribution.publication.create");
    if (ctx instanceof Response) return ctx;
    const channel = ctx.data.channels.find((c) => c.id === params.id);
    if (!channel) return errorResponse(404, "not_found", "Channel not found.");
    if (channel.status !== "connected") {
      return errorResponse(
        412,
        "precondition_failed",
        `Finish setting up ${channel.name} before publishing to it.`,
      );
    }
    const body = (await request.json()) as { agent_id: string; version: string };
    const agent = ctx.data.agents.find((a) => a.id === body.agent_id);
    if (!agent)
      return errorResponse(422, "validation_failed", "Choose an agent.", [
        { field: "agent_id", issue: "Required." },
      ]);
    if (
      channel.publications_list.some((p) => p.agent_id === agent.id && p.version === body.version)
    ) {
      return errorResponse(
        409,
        "conflict",
        `${agent.name} ${body.version} is already published to ${channel.name}.`,
      );
    }
    const approved = agent.approvals.some(
      (a) => a.channel.id === channel.id && a.version === body.version,
    );
    const me = ctx.data.members.find((m) => m.user_id === ctx.userId);
    const now = new Date().toISOString();
    const publication = {
      id: `pub_${Math.random().toString(16).slice(2, 8)}`,
      agent_id: agent.id,
      agent_name: agent.name,
      version: body.version,
      status: approved ? ("live" as const) : ("pending_approval" as const),
      published_at: now,
      published_by: me?.name ?? "You",
    };
    channel.publications_list.unshift(publication);
    channel.last_published_at = now;
    if (!approved) {
      requestApproval(ctx.data, ctx.tenantId, {
        agent,
        version: versionNumber(agent, body.version),
        scope: channel.id,
        requestedBy: ctx.userId,
        justification: `New channel: ${channel.name}.`,
      });
    }
    return HttpResponse.json(publication, { status: 201 });
  }),
];
