# Distribution channel guides

Agent OS serves one authenticated MCP endpoint per installation: Streamable HTTP at
`<gateway>/mcp/v1` (the gateway forwards the `/mcp` prefix to distribution). Each channel is a
tenant's configuration for exposing one exact agent version on one platform.

| Platform | Guide | Auth the platform offers | Agent OS local test credential usable |
| --- | --- | --- | --- |
| ChatGPT | [chatgpt.md](chatgpt.md) | OAuth, none, OAuth or none | No |
| Claude | [claude.md](claude.md) | OAuth (DCR, CIMD), static request header, none | Yes (header) |
| Microsoft 365 Copilot via Copilot Studio | [microsoft-365-copilot.md](microsoft-365-copilot.md) | None, API key (header or query), OAuth 2.0 | Yes (`X-API-Key` header) |
| Custom MCP client | [custom-mcp.md](custom-mcp.md) | Whatever the client sends | Yes |

## Setup status

A status only moves forward on recorded evidence. Agent OS never claims more than it observed.

| Status | Meaning | Evidence |
| --- | --- | --- |
| `configured` | The channel exists for an agent version. Nothing has been proven. | None |
| `locally_verified` | Distribution's own MCP endpoint listed the tools and this agent version, using a short-lived probe credential. | `local_connection_test` that passed |
| `externally_verified` | The same check passed against the channel's public HTTPS URL. Needs `locally_verified` first and external calls enabled (`AGENTOS_DISTRIBUTION_EXTERNAL_CALLS=true`). | `external_connection_test` that passed |
| `published` | An administrator attested a store or directory listing URL after an external verification. Agent OS does not verify listings with the platform. | `publication_record` |

- A failed test is recorded as evidence and leaves the status unchanged.
- Changing the public URL drops external and publication evidence.
- Disabling and re-enabling a channel returns it to `configured`.
- Revoking a channel is final and revokes the credentials bound to it.
- Custom MCP clients have no store, so they cannot be `published`.

## Approval

If the tenant's Core setting requires approval for `agent.distribute`, distribution asks
governance before exposing a version:

- When a channel is configured or re-enabled, and on every MCP discovery and invocation, with
  scope `mcp`.
- Before an external connection test or a publication record, with the channel type as scope:
  `chatgpt`, `claude`, `copilot` or `mcp` (custom clients).

The version's digest is always sent. A denial is `403 forbidden` with governance's reason in
`details[].issue` (for example `approval_missing`). Any error denies the request for these
tenants. Tenants without the rule skip governance.

## What Agent OS does not do

- It does not deploy a public endpoint. Use your own HTTPS reverse proxy or tunnel. External
  calls are off by default.
- It does not submit to any store, directory or admin center.
- It does not provide an OAuth authorization server. Platforms that only accept OAuth (ChatGPT)
  cannot be verified externally with Agent OS credentials.
- Local test credentials (`aosmcp_...`) are for testing. They are not a production authorization
  integration, and they are refused when `AGENTOS_ENV=production` unless explicitly enabled.

Sources were checked on 2026-12-18. Platform requirements change: read the linked pages before
you configure a channel.
