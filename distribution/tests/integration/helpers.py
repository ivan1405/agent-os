import asyncio
import json
import re
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

import httpx
import httpx2
import psycopg
from agentos_messaging import EventEnvelope, JetStreamBroker
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from sqlalchemy.engine import make_url

from agentos_distribution.adapters.mcp_probe import _status_codes
from agentos_distribution.settings import Settings
from tests.integration.fakes import Siblings

TOOLS = ["get_run_status", "invoke_agent", "list_agents"]
INITIALIZE = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {
        "protocolVersion": "2025-06-18",
        "capabilities": {},
        "clientInfo": {"name": "raw-http-test", "version": "0"},
    },
}


@dataclass(frozen=True)
class Running:
    url: str
    settings: Settings

    @property
    def mcp_url(self) -> str:
        return f"{self.url}/mcp/v1"


def libpq(url: str) -> str:
    return make_url(url).set(drivername="postgresql").render_as_string(hide_password=False)


@asynccontextmanager
async def api(service: Running, token: str | None) -> AsyncIterator[httpx.AsyncClient]:
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with httpx.AsyncClient(
        base_url=f"{service.url}/api/v1/distribution", headers=headers, timeout=60
    ) as client:
        yield client


@asynccontextmanager
async def mcp_client(url: str, headers: dict[str, str]) -> AsyncIterator[Client]:
    async with (
        httpx2.AsyncClient(headers=headers, timeout=30) as http,
        Client(
            streamable_http_client(url, http_client=http), read_timeout_seconds=30, cache=None
        ) as client,
    ):
        yield client


def bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def refused(url: str, headers: dict[str, str]) -> set[int]:
    """HTTP error statuses that made the SDK client fail; empty when it listed tools."""
    statuses: list[int] = []

    async def observe(response: httpx2.Response) -> None:
        statuses.append(response.status_code)

    try:
        async with (
            httpx2.AsyncClient(
                headers=headers, timeout=30, event_hooks={"response": [observe]}
            ) as http,
            Client(streamable_http_client(url, http_client=http), cache=None) as client,
        ):
            await client.list_tools()
    except Exception as exc:
        return _status_codes(exc) | {status for status in statuses if status >= 400}
    return set()


async def raw_initialize(url: str, headers: dict[str, str]) -> httpx.Response:
    async with httpx.AsyncClient(timeout=30) as http:
        return await http.post(
            url,
            headers={
                **headers,
                "Content-Type": "application/json",
                "Accept": "application/json, text/event-stream",
            },
            content=json.dumps(INITIALIZE),
        )


def text_of(result: Any) -> str:
    """Tool error text without the SDK's "Error executing tool <name>: " prefix."""
    text = "".join(getattr(item, "text", "") for item in result.content)
    return re.sub(r"^Error executing tool \w+: ", "", text)


async def issue(client: httpx.AsyncClient, **body: Any) -> dict[str, Any]:
    response = await client.post("/credentials", json={"name": "laptop", **body})
    assert response.status_code == 201, response.text
    issued: dict[str, Any] = response.json()
    return issued


async def expose(
    client: httpx.AsyncClient, agent_id: UUID, version: int = 1, kind: str = "mcp"
) -> dict[str, Any]:
    """Configure a channel, which is what makes a version visible over MCP."""
    body = {
        "type": kind,
        "agent_id": str(agent_id),
        "agent_version": version,
        "display_name": f"{kind} v{version}",
    }
    response = await client.post("/channels", json=body)
    assert response.status_code == 201, response.text
    channel: dict[str, Any] = response.json()
    return channel


class Approvals:
    """Publishes governance's approval.decided.v1 to NATS and mirrors it in the fake governance."""

    def __init__(self, siblings: Siblings, nats_url: str, database_url: str) -> None:
        self._siblings = siblings
        self._nats_url = nats_url
        self._database = libpq(database_url)

    async def decide(
        self,
        tenant_id: UUID,
        agent_id: UUID,
        version: int,
        decision: str = "approved",
        *,
        scope: str = "mcp",
        action: str = "agent.distribute",
        occurred_at: datetime | None = None,
        mirror: bool = True,
    ) -> EventEnvelope:
        if mirror:
            self._siblings.decisions[(tenant_id, agent_id, version, scope)] = decision
        published = self._siblings.versions.get((tenant_id, agent_id, version))
        envelope = EventEnvelope.new(
            "approval.decided.v1",
            producer="governance",
            tenant_id=tenant_id,
            data={
                "approval_id": str(uuid4()),
                "agent_id": str(agent_id),
                "agent_version": version,
                "scope": scope,
                "decision": decision,
                "decided_by": str(uuid4()),
                "action": action,
                "digest": published["digest"] if published else None,
            },
            occurred_at=occurred_at,
        )
        broker = await JetStreamBroker.connect(
            self._nats_url, service_id="governance", user="governance", password="unused"
        )
        try:
            assert await broker.publish(envelope)
        finally:
            await broker.close()
        await self.wait_until_processed(envelope.id)
        return envelope

    async def wait_until_processed(self, event_id: UUID, wait_seconds: float = 30.0) -> None:
        deadline = asyncio.get_running_loop().time() + wait_seconds
        async with await psycopg.AsyncConnection.connect(self._database, autocommit=True) as conn:
            while True:
                cursor = await conn.execute(
                    "SELECT 1 FROM event_inbox WHERE event_id = %s", (event_id,)
                )
                if await cursor.fetchone() is not None:
                    return
                if asyncio.get_running_loop().time() > deadline:
                    raise TimeoutError(f"event {event_id} was not processed")
                await asyncio.sleep(0.1)

    async def projection(self, tenant_id: UUID, agent_id: UUID, version: int) -> list[Any]:
        async with await psycopg.AsyncConnection.connect(self._database, autocommit=True) as conn:
            cursor = await conn.execute(
                "SELECT scope, decision FROM approvals WHERE tenant_id = %s AND agent_id = %s "
                "AND agent_version = %s ORDER BY scope",
                (tenant_id, agent_id, version),
            )
            return list(await cursor.fetchall())
