import { CodeBlock } from "@/components/ui/CodeBlock";
import { KeyValues, Panel, PanelHeader } from "@/components/ui/Panel";
import { QueryView } from "@/components/ui/QueryView";
import { LoadingState } from "@/components/ui/States";
import { useEndpoint, type Endpoint } from "../api";

function serverUrl(e: Endpoint): string {
  return /^https?:\/\//.test(e.gateway_mcp_url)
    ? e.gateway_mcp_url
    : `${window.location.origin}${e.mcp_path}`;
}

function clientConfig(e: Endpoint): string {
  const header = e.credential_headers[0] ?? "Authorization";
  const value = header.toLowerCase() === "authorization" ? "Bearer <credential>" : "<credential>";
  return JSON.stringify(
    {
      mcpServers: { "agent-os": { type: "http", url: serverUrl(e), headers: { [header]: value } } },
    },
    null,
    2,
  );
}

/** The Agent OS MCP endpoint that every channel connects to. */
export function McpConnection({ title = "Connect an MCP client" }: { title?: string }) {
  const endpoint = useEndpoint();
  return (
    <Panel aria-labelledby="mcp-connection">
      <PanelHeader id="mcp-connection" title={title} />
      <QueryView
        query={endpoint}
        moduleName="Distribution"
        compact
        loading={<LoadingState label="Loading MCP endpoint" rows={3} />}
      >
        {(e) => (
          <div className="flex flex-col gap-4 p-4">
            <KeyValues
              items={[
                {
                  label: "Server URL",
                  value: <span className="code text-xs break-all">{serverUrl(e)}</span>,
                },
                { label: "Transport", value: "Streamable HTTP" },
                {
                  label: "Authentication",
                  value: e.local_credentials
                    ? `Agent OS credential in ${e.credential_headers.join(" or ") || "Authorization"}`
                    : "Platform sign-in",
                },
                {
                  label: "Tools exposed",
                  value: e.tools.length ? `${e.tools.length} published agents` : "None yet",
                },
              ]}
            />
            <CodeBlock label="MCP client configuration" copy>
              {clientConfig(e)}
            </CodeBlock>
            {e.tools.length ? (
              <div>
                <h3 className="mb-1.5 text-[12.5px] font-medium">Tools</h3>
                <ul className="flex flex-wrap gap-1.5">
                  {e.tools.map((t) => (
                    <li
                      key={t}
                      className="code rounded-sm border border-line bg-surface-2 px-1.5 py-0.5 text-xs"
                    >
                      {t}
                    </li>
                  ))}
                </ul>
              </div>
            ) : null}
            {!e.external_calls ? (
              <p className="text-xs text-muted">
                Agent OS never calls out to these platforms. Clients outside this machine need a
                public HTTPS URL that you put in front of the endpoint.
              </p>
            ) : null}
          </div>
        )}
      </QueryView>
    </Panel>
  );
}
