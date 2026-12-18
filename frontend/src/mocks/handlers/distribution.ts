import { http, HttpResponse } from "msw";
import type { distribution } from "@/lib/api/generated";
import { CHANNEL_TYPES } from "../data/channelTypes";
import { contractState, hex, profileOf, type Channel, type Credential } from "../data/state";
import { errorResponse, guard, paginate, API } from "../http";
import { invalid } from "./registry";

type D = distribution.components["schemas"];

const ORDER: D["SetupStatus"][] = [
  "configured",
  "locally_verified",
  "externally_verified",
  "published",
];
const now = () => new Date().toISOString();

function out(c: Channel): D["ChannelOut"] {
  return {
    id: c.id,
    type: c.type,
    agent_id: c.agent_id,
    agent_version: c.agent_version,
    display_name: c.display_name,
    public_mcp_url: c.public_mcp_url,
    setup_status: c.setup_status,
    state: c.state,
    state_reason: c.state_reason,
    created_at: c.created_at,
    updated_at: c.updated_at,
  };
}

function record(
  c: Channel,
  kind: D["EvidenceKind"],
  passed: boolean,
  reason: string | null,
  reached: D["SetupStatus"],
  by: string,
  details: Record<string, unknown>,
): D["ChannelEvidenceOut"] {
  const before = c.setup_status;
  if (passed && ORDER.indexOf(reached) > ORDER.indexOf(before)) c.setup_status = reached;
  const evidence: D["EvidenceOut"] = {
    id: `evd_${hex(`${c.id}:${Date.now()}:${Math.random()}`, 12)}`,
    kind,
    passed,
    reason,
    recorded_at: now(),
    recorded_by: by,
    status_before: before,
    status_after: c.setup_status,
    details,
  };
  c.evidence.unshift(evidence);
  c.updated_at = evidence.recorded_at;
  return { channel: out(c), evidence };
}

function stripToken({ token: _token, ...rest }: D["IssuedCredentialOut"]): Credential {
  return rest;
}

export const distributionHandlers = [
  http.get(`${API}/distribution/endpoint`, async () => {
    const ctx = await guard("distribution.channels.read");
    if (ctx instanceof Response) return ctx;
    const endpoint: D["EndpointOut"] = {
      mcp_path: "/mcp/v1",
      gateway_mcp_url: `${window.location.origin}/mcp/v1`,
      transport: "streamable_http",
      credential_headers: ["Authorization: Bearer <credential>", "X-API-Key: <credential>"],
      tools: ["list_agents", "invoke_agent", "get_run_status"],
      local_credentials: true,
      external_calls: false,
    };
    return HttpResponse.json(endpoint);
  }),

  http.get(`${API}/distribution/channel-types`, async () => {
    const ctx = await guard("distribution.channels.read");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json(CHANNEL_TYPES);
  }),

  http.get(`${API}/distribution/channels`, async ({ request }) => {
    const ctx = await guard("distribution.channels.read");
    if (ctx instanceof Response) return ctx;
    const url = new URL(request.url);
    const agentId = url.searchParams.get("agent_id");
    const items = contractState(ctx.data)
      .channels.filter((c) => !agentId || c.agent_id === agentId)
      .sort((a, b) => b.updated_at.localeCompare(a.updated_at))
      .map(out);
    return HttpResponse.json(paginate(items, url, 50));
  }),

  http.post(`${API}/distribution/channels`, async ({ request }) => {
    const ctx = await guard("distribution.channels.manage");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as Partial<D["ChannelCreate"]>;
    const problems: { field: string; issue: string }[] = [];
    if (!body.type || !CHANNEL_TYPES.some((t) => t.type === body.type))
      problems.push({ field: "type", issue: "Choose a channel type." });
    if (!body.display_name?.trim())
      problems.push({ field: "display_name", issue: "Enter a display name." });
    if (body.public_mcp_url && !/^https:\/\//.test(body.public_mcp_url))
      problems.push({ field: "public_mcp_url", issue: "Use an https:// URL." });
    if (problems.length) return invalid(problems);
    const state = contractState(ctx.data);
    const agent = state.agents.find((a) => a.id === body.agent_id);
    if (!agent) return errorResponse(404, "not_found", "Agent not found.");
    const version = state.versions.get(agent.id)?.find((v) => v.version === body.agent_version);
    if (!version)
      return errorResponse(404, "not_found", `Version ${body.agent_version} not found.`);
    if (version.status !== "published")
      return errorResponse(409, "conflict", `Version ${version.version} was withdrawn.`);
    const at = now();
    const channel: Channel = {
      id: crypto.randomUUID(),
      type: body.type!,
      agent_id: agent.id,
      agent_version: version.version,
      display_name: body.display_name!.trim(),
      public_mcp_url: body.public_mcp_url ?? null,
      setup_status: "configured",
      state: "active",
      state_reason: null,
      created_at: at,
      updated_at: at,
      profile: profileOf(body.type!),
      evidence: [],
    };
    state.channels.unshift(channel);
    return HttpResponse.json(out(channel), { status: 201 });
  }),

  http.get(`${API}/distribution/channels/:id`, async ({ params }) => {
    const ctx = await guard("distribution.channels.read");
    if (ctx instanceof Response) return ctx;
    const channel = contractState(ctx.data).channels.find((c) => c.id === params.id);
    if (!channel) return errorResponse(404, "not_found", "Channel not found.");
    return HttpResponse.json(channel);
  }),

  http.patch(`${API}/distribution/channels/:id`, async ({ params, request }) => {
    const ctx = await guard("distribution.channels.manage");
    if (ctx instanceof Response) return ctx;
    const channel = contractState(ctx.data).channels.find((c) => c.id === params.id);
    if (!channel) return errorResponse(404, "not_found", "Channel not found.");
    const body = (await request.json()) as D["ChannelUpdate"];
    if (body.public_mcp_url && !/^https:\/\//.test(body.public_mcp_url))
      return invalid([{ field: "public_mcp_url", issue: "Use an https:// URL." }]);
    if (body.display_name) channel.display_name = body.display_name.trim();
    if (body.public_mcp_url !== undefined) channel.public_mcp_url = body.public_mcp_url;
    channel.updated_at = now();
    return HttpResponse.json(out(channel));
  }),

  http.post(`${API}/distribution/channels/:id/tests`, async ({ params, request }) => {
    const ctx = await guard("distribution.channels.manage");
    if (ctx instanceof Response) return ctx;
    const channel = contractState(ctx.data).channels.find((c) => c.id === params.id);
    if (!channel) return errorResponse(404, "not_found", "Channel not found.");
    const { target = "local" } = (await request.json().catch(() => ({}))) as Partial<
      D["ConnectionTestRequest"]
    >;
    const blocked =
      channel.state !== "active"
        ? "The channel is not active."
        : target === "external" && !channel.public_mcp_url
          ? "Add the public MCP URL the platform will call, then test again."
          : null;
    return HttpResponse.json(
      record(
        channel,
        target === "local" ? "local_connection_test" : "external_connection_test",
        blocked === null,
        blocked,
        target === "local" ? "locally_verified" : "externally_verified",
        ctx.userId,
        { target, tools: ["list_agents", "invoke_agent", "get_run_status"] },
      ),
    );
  }),

  http.post(`${API}/distribution/channels/:id/publication`, async ({ params, request }) => {
    const ctx = await guard("distribution.channels.manage");
    if (ctx instanceof Response) return ctx;
    const channel = contractState(ctx.data).channels.find((c) => c.id === params.id);
    if (!channel) return errorResponse(404, "not_found", "Channel not found.");
    const body = (await request.json()) as Partial<D["PublicationRequest"]>;
    if (!body.reference_url || !/^https:\/\//.test(body.reference_url))
      return invalid([{ field: "reference_url", issue: "Use the https:// link to the listing." }]);
    if (ORDER.indexOf(channel.setup_status) < ORDER.indexOf("externally_verified"))
      return errorResponse(
        409,
        "conflict",
        "Pass an external connection test before recording a publication.",
      );
    return HttpResponse.json(
      record(channel, "publication_record", true, null, "published", ctx.userId, {
        reference_url: body.reference_url,
      }),
    );
  }),

  ...(["disable", "enable", "revoke"] as const).map((action) =>
    http.post(`${API}/distribution/channels/:id/${action}`, async ({ params }) => {
      const ctx = await guard("distribution.channels.manage");
      if (ctx instanceof Response) return ctx;
      const channel = contractState(ctx.data).channels.find((c) => c.id === params.id);
      if (!channel) return errorResponse(404, "not_found", "Channel not found.");
      if (channel.state === "revoked")
        return errorResponse(409, "conflict", "This channel was revoked.");
      channel.state =
        action === "enable" ? "active" : action === "disable" ? "disabled" : "revoked";
      channel.state_reason = action === "enable" ? null : `${action}d by an admin`;
      channel.updated_at = now();
      return HttpResponse.json(out(channel));
    }),
  ),

  http.get(`${API}/distribution/credentials`, async ({ request }) => {
    const ctx = await guard("distribution.credentials.manage");
    if (ctx instanceof Response) return ctx;
    return HttpResponse.json(paginate(contractState(ctx.data).credentials, new URL(request.url)));
  }),

  http.post(`${API}/distribution/credentials`, async ({ request }) => {
    const ctx = await guard("distribution.credentials.manage");
    if (ctx instanceof Response) return ctx;
    const body = (await request.json()) as Partial<D["CredentialCreate"]>;
    if (!body.name?.trim()) return invalid([{ field: "name", issue: "Name the credential." }]);
    const token = `aos_${hex(`${Date.now()}:${Math.random()}`, 40)}`;
    const at = Date.now();
    const issued: D["IssuedCredentialOut"] = {
      id: crypto.randomUUID(),
      name: body.name.trim(),
      channel_id: body.channel_id ?? null,
      created_at: new Date(at).toISOString(),
      expires_at: new Date(at + (body.ttl_days ?? 30) * 86_400_000).toISOString(),
      display_prefix: token.slice(0, 12),
      last_used_at: null,
      revoked_at: null,
      status: "active",
      token,
    };
    contractState(ctx.data).credentials.unshift(stripToken(issued));
    return HttpResponse.json(issued, { status: 201 });
  }),

  http.post(`${API}/distribution/credentials/:id/revoke`, async ({ params }) => {
    const ctx = await guard("distribution.credentials.manage");
    if (ctx instanceof Response) return ctx;
    const credential = contractState(ctx.data).credentials.find((c) => c.id === params.id);
    if (!credential) return errorResponse(404, "not_found", "Credential not found.");
    Object.assign(credential, { status: "revoked", revoked_at: now() });
    return HttpResponse.json(credential);
  }),
];
