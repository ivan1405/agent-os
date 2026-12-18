"""Connection tests that drive the official MCP SDK client against an MCP endpoint."""

import asyncio
import ipaddress
import socket
import time
from typing import Any
from uuid import UUID

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from agentos_distribution.application.ports import ProbeResult

REQUIRED_TOOLS = ("get_run_status", "invoke_agent", "list_agents")


def _status_codes(error: BaseException) -> set[int]:
    """HTTP status codes anywhere in an exception tree (task groups wrap transport errors)."""
    found: set[int] = set()
    pending: list[BaseException] = [error]
    seen: set[int] = set()
    while pending:
        current = pending.pop()
        if id(current) in seen:
            continue
        seen.add(id(current))
        if isinstance(current, httpx2.HTTPStatusError):
            found.add(current.response.status_code)
        if isinstance(current, BaseExceptionGroup):
            pending.extend(current.exceptions)
        for linked in (current.__cause__, current.__context__):
            if linked is not None:
                pending.append(linked)
    return found


def _reason(error: BaseException, statuses: list[int]) -> str:
    """The SDK reports HTTP failures as generic MCP errors, so responses are also observed directly."""
    codes = _status_codes(error) | {status for status in statuses if status >= 400}
    if codes & {401, 403}:
        return "unauthorized"
    if codes:
        return "http_error"
    return "unreachable"


class McpConnectionProbe:
    def __init__(self, timeout_seconds: float = 15.0) -> None:
        self._timeout = timeout_seconds

    async def probe(
        self, url: str, token: str, agent_id: UUID, agent_version: int, *, public: bool = False
    ) -> ProbeResult:
        started = time.monotonic()
        if public:
            problem = await _public_address_problem(url)
            if problem is not None:
                elapsed = int((time.monotonic() - started) * 1000)
                return ProbeResult(False, problem, (), False, elapsed)
        tools: tuple[str, ...] = ()
        listed = False
        reason: str | None = None
        statuses: list[int] = []

        async def observe(response: httpx2.Response) -> None:
            statuses.append(response.status_code)

        try:
            async with (
                httpx2.AsyncClient(
                    headers={"Authorization": f"Bearer {token}"},
                    timeout=self._timeout,
                    event_hooks={"response": [observe]},
                ) as http,
                Client(
                    streamable_http_client(url, http_client=http),
                    read_timeout_seconds=self._timeout,
                    cache=None,
                ) as client,
            ):
                listing = await client.list_tools()
                tools = tuple(sorted(tool.name for tool in listing.tools))
                if not set(REQUIRED_TOOLS) <= set(tools):
                    reason = "tools_missing"
                else:
                    result = await client.call_tool("list_agents", {})
                    if result.is_error:
                        reason = "list_agents_failed"
                    else:
                        listed = _lists(result.structured_content, agent_id, agent_version)
                        reason = None if listed else "agent_not_listed"
        except Exception as exc:
            reason = _reason(exc, statuses)
        return ProbeResult(
            passed=reason is None,
            reason=reason,
            tool_names=tools,
            agent_listed=listed,
            duration_ms=int((time.monotonic() - started) * 1000),
        )


async def _public_address_problem(url: str) -> str | None:
    """External tests only reach the internet: every address the host resolves to must be global.
    The host is encoded as the HTTP client encodes it (IDNA 2008). The client resolves again, so
    this narrows DNS rebinding rather than closing it."""
    try:
        target = httpx2.URL(url)
        infos = await asyncio.get_running_loop().getaddrinfo(
            target.raw_host.decode("ascii"), target.port or 443, type=socket.SOCK_STREAM
        )
    except (httpx2.InvalidURL, OSError, UnicodeError):
        return "unreachable"
    addresses = {str(info[4][0]) for info in infos}
    if not addresses or not all(ipaddress.ip_address(item).is_global for item in addresses):
        return "non_public_address"
    return None


def _lists(content: Any, agent_id: UUID, agent_version: int) -> bool:
    agents = content.get("agents") if isinstance(content, dict) else None
    if not isinstance(agents, list):
        return False
    return any(
        isinstance(item, dict)
        and item.get("agent_id") == str(agent_id)
        and item.get("version") == agent_version
        for item in agents
    )
