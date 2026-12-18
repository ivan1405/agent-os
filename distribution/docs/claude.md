# Claude

Status in Agent OS: you can configure, verify locally and verify externally. External
verification needs a public HTTPS URL and external calls enabled. It uses a static header
credential.

## Prerequisites

- **Plans.** Custom connectors using remote MCP are available on Claude, Cowork and Claude
  Desktop on the Free, Pro, Max, Ultra, Team and Enterprise plans. Free users are limited to one
  custom connector.
- **Public HTTPS.** Claude connects from Anthropic's infrastructure, not from your machine. The
  server must be reachable from the public internet on port 443 from Anthropic's IP ranges. A
  server behind a VPN or firewall will not connect. Enterprise plans can use an MCP tunnel
  instead (not available to HIPAA-ready organizations). For local testing, a tunnel such as
  Cloudflare Tunnel or ngrok works. Keep authentication on while tunneling.
- **Host allow-list.** Distribution enables MCP DNS-rebinding protection. Add the public or
  tunnel host to `AGENTOS_DISTRIBUTION_ALLOWED_HOSTS` (for example
  `agents.example.com:*,localhost:*,127.0.0.1:*`).
- **Authentication.** Claude supports OAuth (Dynamic Client Registration or Client ID Metadata
  Document), a **static credential in a request header**, or no authentication. Agent OS uses
  the static header option: `Authorization: Bearer aosmcp_...` or `X-API-Key: aosmcp_...`. On a
  custom connector the person adding it enters the credential once, and **everyone who uses the
  connector shares it**. Issue a credential bound to the channel
  (`POST /api/v1/distribution/credentials` with `channel_id`) so it can only reach that version,
  and revoke it when testing ends.
- **Admin consent.** On Team plans only Owners and Primary Owners add custom connectors. On
  Enterprise plans Owners, Primary Owners and members with a custom role that includes
  **Manage access to Libraries** can add them. Members then connect from their own account.
- **Review.** Directory listing is a separate submission in the developer portal
  (`https://claude.ai/directory/manage`). Free accounts cannot submit. On Team and Enterprise an
  Owner submits, and Enterprise Owners can grant the **Directory** permission. Anthropic
  reviews each submission before listing it.

## Steps

1. Configure the channel with `"type": "claude"` and the public URL, for example
   `https://agents.example.com/mcp/v1`.
2. Run `{"target": "local"}`; the channel becomes `locally_verified`.
3. Expose the gateway over HTTPS and set `AGENTOS_DISTRIBUTION_EXTERNAL_CALLS=true`, then run
   `{"target": "external"}`. Distribution connects to the public URL with the official MCP
   client and a five-minute probe credential. If the tools and the version are listed, the
   channel becomes `externally_verified`.
4. In Claude: add a custom connector with the URL exactly as served, including `/mcp/v1`, and
   enter the channel-bound credential as the request header.
5. Test in a chat: enable the connector from **+ > Connectors**, ask for something that needs
   `list_agents`, and approve the call. There is no staging environment.
6. Claude Code: `claude mcp add --transport http agentos https://agents.example.com/mcp/v1 --header "Authorization: Bearer aosmcp_..."`.

## What each status means here

- `externally_verified` means Agent OS reached your public URL. It does not mean Claude has
  connected. The Claude-side check (step 5) is yours to make.
- `published` must only be recorded with the URL of a listing that Anthropic approved.

## Sources

- Custom connectors using remote MCP: https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp
- Authentication: https://claude.com/docs/connectors/building/authentication
- Testing: https://claude.com/docs/connectors/building/testing
- Add an unlisted connector: https://claude.com/docs/connectors/custom/add-unlisted
- Publish to the directory: https://claude.com/docs/directory/publish
- Claude Code MCP: https://code.claude.com/docs/en/mcp
