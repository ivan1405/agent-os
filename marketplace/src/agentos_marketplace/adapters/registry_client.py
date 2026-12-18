"""HTTP client for the registry's internal API (contracts/http/registry/v1)."""

from typing import Any
from uuid import UUID

import httpx
from agentos_auth import ServiceTokenProvider

from agentos_marketplace.application.errors import RegistryUnavailable
from agentos_marketplace.domain.model import Actor


class RegistryClient:
    def __init__(
        self, base_url: str, tokens: ServiceTokenProvider, http: httpx.AsyncClient
    ) -> None:
        self._base = base_url.rstrip("/")
        self._tokens = tokens
        self._http = http

    async def _request(self, method: str, path: str, **kwargs: Any) -> httpx.Response:
        try:
            headers = await self._tokens.headers()
            response = await self._http.request(
                method, f"{self._base}{path}", headers=headers, timeout=3.0, **kwargs
            )
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise RegistryUnavailable(type(exc).__name__) from exc
        if response.status_code >= 500 or response.status_code in (401, 403):
            raise RegistryUnavailable(f"registry answered {response.status_code}")
        return response

    async def export_page(
        self, cursor: str | None, limit: int
    ) -> tuple[list[dict[str, Any]], str | None]:
        params: dict[str, Any] = {"limit": limit}
        if cursor:
            params["cursor"] = cursor
        response = await self._request("GET", "/internal/v1/catalog/agents", params=params)
        if response.status_code != 200:
            raise RegistryUnavailable(f"catalog export answered {response.status_code}")
        body = response.json()
        return list(body["items"]), body["next_cursor"]

    async def get_agent(self, tenant_id: UUID, agent_id: UUID) -> dict[str, Any] | None:
        response = await self._request(
            "GET", f"/internal/v1/agents/{agent_id}", params={"tenant_id": str(tenant_id)}
        )
        if response.status_code == 404:
            return None
        if response.status_code != 200:
            raise RegistryUnavailable(f"agent read answered {response.status_code}")
        body: dict[str, Any] = response.json()
        return body

    async def check_access(
        self, actor: Actor, action: str, agent_id: UUID, version: int | None
    ) -> dict[str, Any]:
        response = await self._request(
            "POST",
            "/internal/v1/access-checks",
            json={
                "tenant_id": str(actor.tenant_id),
                "principal": {"user_id": str(actor.user_id), "role": actor.role},
                "action": action,
                "agent_id": str(agent_id),
                "version": version,
            },
        )
        if response.status_code != 200:
            raise RegistryUnavailable(f"access check answered {response.status_code}")
        body: dict[str, Any] = response.json()
        return body

    async def live(self) -> None:
        try:
            response = await self._http.get(f"{self._base}/health/live", timeout=2.0)
        except httpx.HTTPError as exc:
            raise RegistryUnavailable(type(exc).__name__) from exc
        if response.status_code != 200:
            raise RegistryUnavailable(f"registry answered {response.status_code}")
