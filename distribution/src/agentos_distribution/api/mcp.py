"""The MCP endpoint: the official SDK server over Streamable HTTP behind credential authentication.

Each HTTP request is authenticated before the SDK sees it, so revocation and disabling take effect
on the next request. Tools re-check approval and access through the application layer.
"""

from collections.abc import Awaitable
from typing import Annotated, Any

from agentos_service_kit import current_correlation_id
from agentos_service_kit.errors import error_body
from fastapi import FastAPI
from mcp.server import MCPServer
from mcp.server.mcpserver import Context
from mcp.server.mcpserver.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import BaseModel, Field
from starlette.datastructures import Headers
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import ASGIApp, Receive, Scope, Send

from agentos_distribution.application.errors import DistributionError
from agentos_distribution.application.mcp_service import Caller, McpService, RunView
from agentos_distribution.settings import Settings

MCP_PATH = "/mcp/v1"
TOOLS = ("list_agents", "invoke_agent", "get_run_status")
_CALLER = "agentos_mcp_caller"
_CORRELATION = "agentos_mcp_correlation_id"
INSTRUCTIONS = (
    "Agent OS exposes the agent versions your workspace configured for MCP. Call "
    "list_agents first. Then call invoke_agent with an agent_id, the exact version and an input object "
    "that matches that version's input_schema. If the returned status is queued or running, "
    "call get_run_status with the run_id until it finishes. Large outputs are truncated."
)


class AgentSummary(BaseModel):
    agent_id: str
    version: int
    name: str
    description: str
    input_schema: dict[str, Any] | None = Field(
        description="JSON Schema for invoke_agent's input; null when too large to list."
    )
    input_schema_omitted: bool


class AgentList(BaseModel):
    agents: list[AgentSummary]


class RunResult(BaseModel):
    run_id: str
    agent_id: str
    version: int
    status: str = Field(description="queued, running, succeeded, failed, cancelled or timed_out")
    output: Any = Field(default=None, description="The run output when it fits the size bound.")
    output_truncated: bool
    output_bytes: int
    output_preview: str | None = Field(
        default=None, description="Leading part of an output that exceeded the size bound."
    )
    error_code: str | None = None


def _run_result(view: RunView) -> RunResult:
    return RunResult(
        run_id=view.run_id,
        agent_id=str(view.agent_id),
        version=view.version,
        status=view.status,
        output=view.output.output,
        output_truncated=view.output.truncated,
        output_bytes=view.output.size_bytes,
        output_preview=view.output.preview,
        error_code=view.error_code,
    )


def _caller(ctx: Context) -> tuple[Caller, str | None]:
    request = ctx.request_context.request
    scope = getattr(request, "scope", None)
    state = scope.get("state") if isinstance(scope, dict) else None
    caller = state.get(_CALLER) if isinstance(state, dict) else None
    if not isinstance(caller, Caller) or not isinstance(state, dict):
        raise ToolError("unauthenticated: send an Agent OS MCP credential")
    correlation_id = state.get(_CORRELATION)
    return caller, correlation_id if isinstance(correlation_id, str) else None


async def _tool[T](call: Awaitable[T]) -> T:
    try:
        return await call
    except DistributionError as exc:
        details = "; ".join(f"{d['field']} {d['issue']}" for d in exc.details or [])
        suffix = f" ({details})" if details else ""
        raise ToolError(f"{exc.reason}: {exc.message}{suffix}") from None


def build_server(service: McpService, version: str) -> MCPServer:
    server = MCPServer(
        name="agentos-distribution",
        title="Agent OS",
        instructions=INSTRUCTIONS,
        version=version,
    )

    @server.tool(
        name="list_agents",
        title="List approved agents",
        description=(
            "Use this first. Lists the agent versions this credential may invoke, with each "
            "version's input_schema. Only published versions approved for MCP are listed."
        ),
        annotations=ToolAnnotations(
            read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
        ),
    )
    async def list_agents(ctx: Context) -> AgentList:
        caller, correlation_id = _caller(ctx)
        agents = await _tool(service.list_agents(caller, correlation_id))
        return AgentList(
            agents=[
                AgentSummary(
                    agent_id=str(agent.agent_id),
                    version=agent.version,
                    name=agent.name,
                    description=agent.description,
                    input_schema=agent.input_schema,
                    input_schema_omitted=agent.input_schema_omitted,
                )
                for agent in agents
            ]
        )

    @server.tool(
        name="invoke_agent",
        title="Invoke an approved agent version",
        description=(
            "Runs one exact agent version from list_agents. The input object must match that "
            "version's input_schema. Returns the run status and, when finished, its output."
        ),
        annotations=ToolAnnotations(
            read_only_hint=False,
            destructive_hint=False,
            idempotent_hint=False,
            open_world_hint=True,
        ),
    )
    async def invoke_agent(
        agent_id: Annotated[str, Field(description="agent_id from list_agents", max_length=64)],
        version: Annotated[int, Field(description="exact version from list_agents", ge=1)],
        input: Annotated[
            dict[str, Any], Field(description="arguments matching the version's input_schema")
        ],
        ctx: Context,
    ) -> RunResult:
        caller, correlation_id = _caller(ctx)
        view = await _tool(service.invoke(caller, agent_id, version, input, correlation_id))
        return _run_result(view)

    @server.tool(
        name="get_run_status",
        title="Get run status",
        description="Use this to poll a run started with invoke_agent until it finishes.",
        annotations=ToolAnnotations(
            read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False
        ),
    )
    async def get_run_status(
        run_id: Annotated[str, Field(description="run_id from invoke_agent", max_length=200)],
        ctx: Context,
    ) -> RunResult:
        caller, correlation_id = _caller(ctx)
        return _run_result(await _tool(service.run_status(caller, run_id, correlation_id)))

    return server


class McpAuthMiddleware:
    """Authenticates every HTTP request to the MCP endpoint before the SDK handles it."""

    def __init__(self, app: ASGIApp, service: McpService) -> None:
        self._app = app
        self._service = service

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self._app(scope, receive, send)
            return
        correlation_id = current_correlation_id()
        try:
            caller = await self._service.authenticate(Headers(scope=scope), correlation_id)
        except DistributionError as exc:
            headers = (
                {"WWW-Authenticate": 'Bearer realm="agentos-mcp"'} if exc.status == 401 else None
            )
            response = JSONResponse(
                error_body(exc.code, exc.message), status_code=exc.status, headers=headers
            )
            await response(scope, receive, send)
            return
        state = scope.setdefault("state", {})
        state[_CALLER] = caller
        state[_CORRELATION] = correlation_id
        await self._app(scope, receive, send)


MCP_PATH_ITEM: dict[str, Any] = {
    "post": {
        "tags": ["mcp"],
        "operationId": "callMcp",
        "summary": "MCP over Streamable HTTP",
        "description": (
            "Stateless Streamable HTTP endpoint of the official MCP SDK with JSON responses. "
            "Tools: list_agents, invoke_agent, get_run_status. Every request needs "
            "`Authorization: Bearer <access token or local credential>` or `X-API-Key`."
        ),
        "requestBody": {
            "required": True,
            "content": {
                "application/json": {
                    "schema": {"type": "object", "description": "A JSON-RPC 2.0 message."}
                }
            },
        },
        "responses": {
            "200": {
                "description": "JSON-RPC response.",
                "content": {"application/json": {"schema": {"type": "object"}}},
            },
            "202": {"description": "Notification or response accepted."},
        },
    }
}
"""The mounted SDK app is not a FastAPI route; this documents it in the live OpenAPI schema."""


def _document_mcp(app: FastAPI) -> None:
    generate = app.openapi

    def openapi() -> dict[str, Any]:
        schema = generate()
        schema["paths"].setdefault(MCP_PATH, MCP_PATH_ITEM)
        return schema

    app.openapi = openapi  # type: ignore[method-assign]


def host_patterns(allowed: tuple[str, ...]) -> list[str]:
    """The SDK matches `host:*` only when the Host header has a port; requests on the default HTTPS
    port carry none, so each port wildcard also admits its bare host."""
    patterns = list(allowed)
    for item in allowed:
        if item.endswith(":*") and item[:-2] not in patterns:
            patterns.append(item[:-2])
    return patterns


def mount_mcp(app: FastAPI, service: McpService, settings: Settings, version: str) -> MCPServer:
    server = build_server(service, version)
    inner = server.streamable_http_app(
        streamable_http_path=MCP_PATH,
        json_response=True,
        stateless_http=True,
        transport_security=TransportSecuritySettings(
            enable_dns_rebinding_protection=True,
            allowed_hosts=host_patterns(settings.allowed_hosts),
            allowed_origins=["http://localhost:*", "http://127.0.0.1:*"],
        ),
    )
    app.router.routes.append(
        Route(MCP_PATH, endpoint=McpAuthMiddleware(inner, service), include_in_schema=False)
    )
    _document_mcp(app)
    return server
