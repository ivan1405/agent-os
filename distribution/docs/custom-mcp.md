# Custom MCP clients

Any MCP client that supports Streamable HTTP and custom request headers can connect. This
includes scripts that use the official SDKs, the MCP Inspector, and IDE agents. Custom clients
have no store, so the channel can reach `externally_verified` at most.

## Prerequisites

- Network access to the Agent OS gateway. By default it is local (`http://localhost:8080/mcp/v1`).
- A credential sent on every request, using one of:
  - `Authorization: Bearer aosmcp_...` (a local test credential)
  - `X-API-Key: aosmcp_...`
  - `Authorization: Bearer <Agent OS access token>` (a signed-in user session)
- A configured, active channel of type `mcp` (or any other type) for the agent version. Only versions with an active channel are
  listed or can be invoked. If the tenant requires approval, the version also needs governance
  approval for scope `mcp`.

## Tools

| Tool | Arguments | Result |
| --- | --- | --- |
| `list_agents` | none | Exposed versions with `agent_id`, `version`, `name`, `description` and `input_schema`. |
| `invoke_agent` | `agent_id`, `version`, `input` | Run status and bounded output. `input` must match that version's input schema exactly. |
| `get_run_status` | `run_id` | The same shape, for runs you started. |

Results larger than the configured limit return `output: null`, `output_truncated: true`, the
size in bytes and a short preview.

## Python SDK example

```python
import httpx
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

headers = {"Authorization": "Bearer aosmcp_..."}
async with (
    httpx.AsyncClient(headers=headers) as http,
    Client(streamable_http_client("http://localhost:8080/mcp/v1", http_client=http)) as client,
):
    agents = await client.call_tool("list_agents", {})
```

The SDK reports HTTP errors as a generic MCP error. A raw request shows the status and the
Agent OS error body (`401 unauthenticated`, `403 forbidden`).

## Inspector

`npx @modelcontextprotocol/inspector@latest`, then connect to the URL with transport
**Streamable HTTP** and an `Authorization` header.

## Sources

- MCP transports (Streamable HTTP): https://modelcontextprotocol.io/specification/2025-06-18/basic/transports
- MCP Python SDK: https://github.com/modelcontextprotocol/python-sdk
