import asyncio
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_runtime.adapters.store import RunStore
from agentos_runtime.adapters.tables import outbox
from agentos_runtime.application.executor import Executor
from agentos_runtime.application.runs import utcnow
from agentos_runtime.main import Wiring
from tests.conftest import BUILDER, TENANT, FakeCore
from tests.fakes import AGENT, FakeGateway, FakeGovernance, FakeRegistry, FakeRequirements


@dataclass
class Harness:
    client: httpx.AsyncClient
    engine: AsyncEngine
    wiring: Wiring
    registry: FakeRegistry
    requirements: FakeRequirements
    governance: FakeGovernance
    gateway: FakeGateway
    core: FakeCore
    mint: Callable[..., str]
    service_token: Callable[[str], str]
    executor: Executor = field(init=False)

    def __post_init__(self) -> None:
        self.executor = self.make_executor()

    def make_executor(self, worker: str = "worker-1", shift: timedelta | None = None) -> Executor:
        clock = (lambda: utcnow() + shift) if shift else utcnow
        return Executor(
            RunStore(self.engine),
            self.gateway,
            self.registry,
            self.requirements,
            self.governance,
            self.wiring.licensing,
            self.wiring.rates,
            worker_id=worker,
            clock=clock,
            poll_seconds=0.02,
        )

    def user(
        self, sub: str = BUILDER, role: str = "builder", tenant: UUID = TENANT, **headers: str
    ) -> dict[str, str]:
        token = self.mint(sub=sub, role=role, tid=str(tenant))
        return {"Authorization": f"Bearer {token}", **headers}

    def service(self, service_id: str, **headers: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.service_token(service_id)}", **headers}

    async def start(
        self,
        version: int = 1,
        payload: dict[str, Any] | None = None,
        *,
        headers: dict[str, str] | None = None,
        agent: UUID = AGENT,
    ) -> httpx.Response:
        return await self.client.post(
            "/api/v1/runtime/runs",
            json={
                "agent_id": str(agent),
                "agent_version": version,
                "input": payload or {"question": "Which hardware is in stock?"},
            },
            headers=headers or self.user(),
        )

    async def drain(self) -> int:
        count = 0
        while await self.executor.run_once():
            count += 1
        return count

    async def run(self, run_id: str, headers: dict[str, str] | None = None) -> dict[str, Any]:
        response = await self.client.get(
            f"/api/v1/runtime/runs/{run_id}", headers=headers or self.user()
        )
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body

    async def events(self) -> list[dict[str, Any]]:
        async with self.engine.connect() as conn:
            rows = await conn.execute(select(outbox.c.payload).order_by(outbox.c.created_at))
            return [row.payload for row in rows]

    async def sql(self, statement: str, **params: Any) -> None:
        async with self.engine.begin() as conn:
            await conn.execute(text(statement), params)


async def wait_for(predicate: Callable[[], bool], attempts: int = 500) -> None:
    for _ in range(attempts):
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("condition not reached")
