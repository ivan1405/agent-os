# ChatGPT

Status in Agent OS: you can configure a channel and verify it locally. External verification is
refused because ChatGPT does not accept static API keys and Agent OS has no OAuth server.

## Prerequisites

- **Public HTTPS endpoint.** ChatGPT must reach the server through a public HTTPS endpoint or an
  OpenAI Secure MCP Tunnel. A development tunnel or HTTPS forwarding service is enough for
  testing. It does not replace the public HTTPS endpoint required for plugin submission.
- **Transport.** ChatGPT supports SSE and streaming HTTP. Agent OS serves Streamable HTTP at
  `/mcp/v1`.
- **Authentication.** ChatGPT offers **OAuth**, **No authentication**, and **OAuth or no
  authentication**. It has no API-key header option, so Agent OS local test credentials cannot
  be used. Exposing Agent OS without authentication is not supported. A ChatGPT connection
  needs an OAuth authorization server in front of distribution that issues tokens distribution
  accepts. This is not provided yet (see the module README, known gaps).
- **Account and workspace.** Use ChatGPT on the web. Workspace permissions and security
  restrictions, including Lockdown, apply to adding and using custom MCP servers.
- **Admin consent.** In a managed workspace, an admin creates the workspace plugin:
  **Admin console → Plugins → Add → Create MCP plugin**. **Use dynamic tools** is on by default
  for new workspace MCP plugins. Apps can show **Disabled by admin** until an admin allows them.
- **Review.** Public listing is a separate submission. Organization owners (or members with
  **Apps Management Write**) submit from the OpenAI platform. Individual or business
  verification is required to publish. The portal asks for domain verification on the MCP
  hostname and review information, including reviewer test credentials. The endpoint must be on
  a public domain, not a local or test endpoint.

## Steps

1. Configure the channel:
   `POST /api/v1/distribution/channels` with
   `{"type": "chatgpt", "agent_id": "...", "agent_version": 3, "display_name": "...",
   "public_mcp_url": "https://agents.example.com/mcp/v1"}`.
2. Run the local test: `POST /api/v1/distribution/channels/{id}/tests` with
   `{"target": "local"}`. On success the channel becomes `locally_verified`.
3. Optional manual check: inspect the endpoint with the MCP Inspector
   (`npx @modelcontextprotocol/inspector@latest`) using a local test credential as a bearer token.
4. In ChatGPT: go to **ChatGPT Plugins** (`https://chatgpt.com/plugins`), select the plus button,
   then **Add custom MCP server**. Enter a name and the **Server URL**, or select **Tunnel**.
   This needs the OAuth setup described above.
5. After tool changes, refresh the plugin metadata from the plugin's details page.

`list_agents` and `get_run_status` declare `readOnlyHint`. ChatGPT treats tools without the hint
(`invoke_agent`) as write actions and asks the user to confirm them.

## What each status means here

- `configured`: the channel exists.
- `locally_verified`: Agent OS's own endpoint listed the version.
- `externally_verified`: not reachable with Agent OS today. The external test is refused with
  reason `oauth_required`.
- `published`: requires `externally_verified`. Record it only with the URL of a listing that
  OpenAI approved.

## Sources

- Connect from ChatGPT (custom MCP servers): https://developers.openai.com/api/docs/guides/custom-mcp-server
- Connect a plugin to ChatGPT: https://developers.openai.com/plugins/deploy/connect-chatgpt
- Submit a plugin: https://developers.openai.com/plugins/deploy/submission
- App review: https://developers.openai.com/plugins/deploy/app-review
- Connected apps in ChatGPT (workspace availability): https://help.openai.com/en/articles/11487775-connected-apps-in-chatgpt
