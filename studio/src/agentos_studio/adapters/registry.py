"""Registry's internal API for Studio (`contracts/http/registry/v1/openapi.yaml`, workstream B):
`createNativeAgent` and `createNativeVersion`, both idempotent per `Idempotency-Key`."""

from datetime import datetime
from typing import Any
from uuid import UUID

import httpx
from agentos_auth import ServiceTokenProvider

from agentos_studio.application.ports import (
    PublishedVersion,
    RegistryRejected,
    RegistryUnavailable,
)

DEFINITE = frozenset({403, 404, 409, 422})


def _details(response: httpx.Response) -> list[dict[str, str]]:
    try:
        raw = response.json().get("error", {}).get("details") or []
    except (ValueError, AttributeError):
        return []
    return [
        {"field": str(item.get("field")), "issue": str(item.get("issue"))}
        for item in raw
        if isinstance(item, dict)
    ][:20]


class HttpRegistry:
    def __init__(
        self, http: httpx.AsyncClient, base_url: str, tokens: ServiceTokenProvider
    ) -> None:
        self._http = http
        self._base = f"{base_url.rstrip('/')}/internal/v1"
        self._tokens = tokens

    async def create_agent(self, body: dict[str, Any], key: str) -> UUID:
        data = await self._post("/agents", body, key)
        try:
            if data["tenant_id"] != body["tenant_id"] or data["kind"] != "native":
                raise ValueError("registry answered for another agent")
            return UUID(str(data["id"]))
        except (KeyError, TypeError, ValueError) as exc:
            raise RegistryUnavailable() from exc

    async def publish_version(
        self, agent_id: UUID, body: dict[str, Any], key: str
    ) -> PublishedVersion:
        data = await self._post(f"/agents/{agent_id}/versions", body, key)
        try:
            if (data["tenant_id"], data["agent_id"]) != (body["tenant_id"], str(agent_id)):
                raise ValueError("registry answered for another agent")
            return PublishedVersion(
                agent_id=UUID(str(data["agent_id"])),
                version=int(data["version"]),
                digest=str(data["digest"]),
                published_at=datetime.fromisoformat(str(data["published_at"])),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise RegistryUnavailable() from exc

    async def _post(self, path: str, body: dict[str, Any], key: str) -> dict[str, Any]:
        try:
            headers = {**await self._tokens.headers(), "Idempotency-Key": key}
            response = await self._http.post(
                f"{self._base}{path}", json=body, headers=headers, timeout=5.0
            )
        except httpx.HTTPError as exc:
            raise RegistryUnavailable() from exc
        if response.status_code in DEFINITE:
            raise RegistryRejected(response.status_code, _details(response))
        if response.status_code not in (200, 201):
            raise RegistryUnavailable()
        try:
            data = response.json()
        except ValueError as exc:
            raise RegistryUnavailable() from exc
        if not isinstance(data, dict):
            raise RegistryUnavailable()
        return data
