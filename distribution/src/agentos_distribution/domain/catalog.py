"""What each channel needs, from the platforms' official documentation (see distribution/docs/)."""

from dataclasses import dataclass

from agentos_distribution.domain.channels import ChannelType


@dataclass(frozen=True, slots=True)
class ChannelProfile:
    type: ChannelType
    label: str
    guide: str
    transport: str
    platform_auth: tuple[str, ...]
    accepts_static_credential: bool
    publication: str
    prerequisites: tuple[str, ...]
    sources: tuple[str, ...]


PROFILES: dict[ChannelType, ChannelProfile] = {
    ChannelType.CHATGPT: ChannelProfile(
        type=ChannelType.CHATGPT,
        label="ChatGPT",
        guide="docs/chatgpt.md",
        transport="streamable_http",
        platform_auth=("oauth", "none", "oauth_or_none"),
        accepts_static_credential=False,
        publication="Public listing needs OpenAI organization verification, submission and review.",
        prerequisites=(
            "Public HTTPS endpoint reachable by ChatGPT, or an OpenAI Secure MCP Tunnel.",
            "OAuth authorization server: ChatGPT offers OAuth or no authentication, so Agent OS "
            "local test credentials cannot be used.",
            "ChatGPT on the web; workspace permissions and security settings must allow custom "
            "MCP servers. Workspace admins manage workspace plugins in the Admin console.",
            "Directory submission requires a public domain (no local or test endpoint), "
            "verification and OpenAI review.",
        ),
        sources=(
            "https://developers.openai.com/api/docs/guides/custom-mcp-server",
            "https://developers.openai.com/plugins/deploy/connect-chatgpt",
            "https://developers.openai.com/plugins/deploy/submission",
            "https://developers.openai.com/plugins/deploy/app-review",
            "https://help.openai.com/en/articles/11487775-connected-apps-in-chatgpt",
        ),
    ),
    ChannelType.CLAUDE: ChannelProfile(
        type=ChannelType.CLAUDE,
        label="Claude",
        guide="docs/claude.md",
        transport="streamable_http",
        platform_auth=("oauth", "static_headers", "none"),
        accepts_static_credential=True,
        publication="Directory listing needs submission and Anthropic review.",
        prerequisites=(
            "Public HTTPS endpoint on port 443 reachable from Anthropic's IP ranges, or an MCP "
            "tunnel on Enterprise plans.",
            "A request-header credential (Authorization or X-API-Key) entered when the connector "
            "is added; it is shared by everyone who uses the connector.",
            "On Team and Enterprise plans an Owner (or a role that can manage libraries) adds the "
            "custom connector for the organization.",
            "Directory listing is a separate submission reviewed by Anthropic.",
        ),
        sources=(
            "https://support.claude.com/en/articles/11175166-get-started-with-custom-connectors-using-remote-mcp",
            "https://claude.com/docs/connectors/building/authentication",
            "https://claude.com/docs/connectors/building/testing",
            "https://claude.com/docs/connectors/custom/add-unlisted",
            "https://claude.com/docs/directory/publish",
            "https://code.claude.com/docs/en/mcp",
        ),
    ),
    ChannelType.COPILOT: ChannelProfile(
        type=ChannelType.COPILOT,
        label="Microsoft 365 Copilot (Copilot Studio)",
        guide="docs/microsoft-365-copilot.md",
        transport="streamable_http",
        platform_auth=("none", "api_key", "oauth2"),
        accepts_static_credential=True,
        publication=(
            "Availability in Microsoft 365 Copilot is governed by Microsoft 365 admins; "
            "Microsoft MCP certification is a separate review."
        ),
        prerequisites=(
            "Public HTTPS endpoint using the Streamable transport (SSE is no longer supported).",
            "Generative orchestration turned on for the Copilot Studio agent.",
            "API key in a request header (X-API-Key) or OAuth 2.0; the key is stored in the "
            "Power Platform connection.",
            "Publishing the agent to Microsoft 365 Copilot and Teams needs Microsoft 365 admin "
            "approval for organization-wide availability.",
        ),
        sources=(
            "https://learn.microsoft.com/en-us/microsoft-copilot-studio/agent-extend-action-mcp",
            "https://learn.microsoft.com/en-us/microsoft-copilot-studio/mcp-add-existing-server-to-agent",
            "https://learn.microsoft.com/en-us/microsoft-copilot-studio/mcp-troubleshooting",
            "https://learn.microsoft.com/en-us/microsoft-copilot-studio/publication-add-bot-to-microsoft-teams",
            "https://learn.microsoft.com/en-us/microsoft-agent-365/admin/manage-plugins-skills-mcp-servers",
            "https://learn.microsoft.com/en-us/mcp-servers/mcp-certification",
        ),
    ),
    ChannelType.MCP: ChannelProfile(
        type=ChannelType.MCP,
        label="Custom MCP client",
        guide="docs/custom-mcp.md",
        transport="streamable_http",
        platform_auth=("bearer", "x_api_key"),
        accepts_static_credential=True,
        publication="Not applicable: custom clients have no store or directory.",
        prerequisites=(
            "An MCP client that supports Streamable HTTP and custom request headers.",
            "Network access to the Agent OS gateway (local by default).",
        ),
        sources=(
            "https://modelcontextprotocol.io/specification/2025-06-18/basic/transports",
            "https://github.com/modelcontextprotocol/python-sdk",
        ),
    ),
}
