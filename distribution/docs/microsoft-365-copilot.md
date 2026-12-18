# Microsoft 365 Copilot (via Copilot Studio)

Status in Agent OS: you can configure, verify locally and verify externally. External
verification needs a public HTTPS URL and external calls enabled. Copilot Studio uses an API key
header.

## Prerequisites

- **Transport.** Copilot Studio supports the Streamable transport. SSE is no longer supported
  for MCP after August 2025. Agent OS serves Streamable HTTP at `/mcp/v1`.
- **Public HTTPS.** Copilot Studio must reach the server from the internet. Add the public
  host to `AGENTOS_DISTRIBUTION_ALLOWED_HOSTS`.
- **Generative orchestration** must be on for the Copilot Studio agent to use MCP tools.
- **Environment.** Agent makers need permission to create and access a Copilot Studio
  environment.
- **Authentication.** The MCP onboarding wizard offers **None**, **API key** (in a **Header** or
  as a **Query** parameter) and **OAuth 2.0** (dynamic discovery, dynamic, or manual). For
  Agent OS choose **API key**, type **Header**, header name `X-API-Key`. The value is an Agent
  OS credential bound to the channel. The user of the agent provides the key when creating the
  connection. Never use the query option: it puts the credential in URLs and logs.
- **Admin consent.**
  - Publishing the agent to Teams and Microsoft 365 Copilot requires the organization to allow
    Power Platform apps in Teams.
  - Making the agent available to everyone requires submitting it for admin approval
    (**Built for your org** / **Built by your org**).
  - Microsoft 365 admins control plugin and MCP server availability in the Microsoft 365 admin
    center. Access requests are reviewed under **Agents > Tools > Requests**.
- **Review.** Microsoft MCP server certification is a separate review with its own intake form.
  During the preview only a limited number of submissions are processed. A configured
  connector is not certification.

## Steps

1. Configure the channel with `"type": "copilot"` and the public URL.
2. Run `{"target": "local"}`, then, with external calls enabled, `{"target": "external"}`.
3. In Copilot Studio, open the agent and go to **Tools → Add a tool → New tool → Model Context
   Protocol**. Enter the server name, a description (the orchestrator uses it to choose the
   server), and the server URL. Choose **API key → Header → `X-API-Key`**, select **Create**,
   create a new connection with the credential, and select **Add to agent**.
4. Test the agent in Copilot Studio. Newly added or changed tools may not appear immediately.
5. Publish the agent to Teams and Microsoft 365 Copilot and ask your admin to approve it. Then
   record the publication with the admin-approved listing URL.

Alternative: create a custom connector in Power Apps from an OpenAPI (Swagger 2.0) file that
declares the MCP Streamable endpoint. Microsoft's documentation has a sample file.

## Sources

- Extend an agent with MCP: https://learn.microsoft.com/en-us/microsoft-copilot-studio/agent-extend-action-mcp
- Connect an existing MCP server: https://learn.microsoft.com/en-us/microsoft-copilot-studio/mcp-add-existing-server-to-agent
- Create a new MCP server: https://learn.microsoft.com/en-us/microsoft-copilot-studio/mcp-create-new-server
- Troubleshooting: https://learn.microsoft.com/en-us/microsoft-copilot-studio/mcp-troubleshooting
- Publish to Teams and Microsoft 365 Copilot: https://learn.microsoft.com/en-us/microsoft-copilot-studio/publication-add-bot-to-microsoft-teams
- Admin management of plugins and MCP servers: https://learn.microsoft.com/en-us/microsoft-agent-365/admin/manage-plugins-skills-mcp-servers
- MCP server certification: https://learn.microsoft.com/en-us/mcp-servers/mcp-certification
