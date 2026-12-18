from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from uuid import UUID

import httpx

from tests.conftest import BUILDER, TENANT, FakeCore
from tests.fakes import FakeRegistry

DRAFT: dict[str, Any] = {
    "name": "Expense categorizer",
    "description": "Synthetic native agent for tests.",
    "instructions": "Answer with the expense category of the receipt.",
    "model": {
        "provider": "local",
        "model": "deterministic",
        "parameters": {"max_output_tokens": 256},
    },
    "tools": ["catalog.search"],
    "input_schema": {
        "type": "object",
        "required": ["text"],
        "properties": {"text": {"type": "string"}},
    },
    "test_inputs": [{"text": "Taxi receipt 12.50"}],
}


@dataclass
class Studio:
    client: httpx.AsyncClient
    registry: FakeRegistry
    core: FakeCore
    mint: Callable[..., str]

    def user(
        self, sub: str = BUILDER, role: str = "builder", tenant: UUID = TENANT
    ) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.mint(sub=sub, role=role, tid=str(tenant))}"}

    async def create(self, headers: dict[str, str] | None = None, **fields: Any) -> httpx.Response:
        return await self.client.post(
            "/api/v1/studio/drafts", json={**DRAFT, **fields}, headers=headers or self.user()
        )

    async def draft(self, **fields: Any) -> dict[str, Any]:
        response = await self.create(**fields)
        assert response.status_code == 201, response.text
        body: dict[str, Any] = response.json()
        return body

    async def patch(
        self,
        draft_id: str,
        changes: dict[str, Any],
        if_match: str | None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        sent = dict(headers or self.user())
        if if_match is not None:
            sent["If-Match"] = if_match
        return await self.client.patch(
            f"/api/v1/studio/drafts/{draft_id}", json=changes, headers=sent
        )

    async def publish(
        self,
        draft_id: str,
        key: str = "publish-1",
        if_match: str | None = None,
        headers: dict[str, str] | None = None,
    ) -> httpx.Response:
        sent = {**(headers or self.user()), "Idempotency-Key": key}
        if if_match is not None:
            sent["If-Match"] = if_match
        return await self.client.post(f"/api/v1/studio/drafts/{draft_id}/publish", headers=sent)

    async def revert(
        self, draft_id: str, version: int, key: str, if_match: str | None
    ) -> httpx.Response:
        sent = {**self.user(), "Idempotency-Key": key}
        if if_match is not None:
            sent["If-Match"] = if_match
        return await self.client.post(
            f"/api/v1/studio/drafts/{draft_id}/revert", json={"version": version}, headers=sent
        )
