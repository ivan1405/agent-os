"""Ports to runtime (live execution) and licensing. Every failure denies or errors the case."""

import logging
from typing import Any
from uuid import UUID

import httpx
from agentos_auth import EntitlementClient

from agentos_evaluations.application.ports import (
    ExecutionFailedError,
    HeaderProvider,
    PortUnavailableError,
)

_log = logging.getLogger("agentos.evaluations.runtime")
_UNAVAILABLE = {502, 503, 504}


class RuntimeLiveRunner:
    """Calls the proposed `POST {runtime}/internal/v1/executions` with purpose `evaluation`."""

    def __init__(
        self,
        runtime_url: str,
        tokens: HeaderProvider,
        http: httpx.AsyncClient,
        timeout: float = 60.0,
    ) -> None:
        self._url = f"{runtime_url.rstrip('/')}/internal/v1/executions"
        self._tokens = tokens
        self._http = http
        self._timeout = timeout

    async def execute(
        self, tenant_id: UUID, agent_id: UUID, agent_version: int, case_input: Any
    ) -> Any:
        body = {
            "tenant_id": str(tenant_id),
            "agent_id": str(agent_id),
            "agent_version": agent_version,
            "input": case_input,
            "purpose": "evaluation",
        }
        try:
            response = await self._http.post(
                self._url, json=body, headers=await self._tokens.headers(), timeout=self._timeout
            )
        except httpx.HTTPError as exc:
            raise PortUnavailableError("runtime") from exc
        if response.status_code in _UNAVAILABLE:
            raise PortUnavailableError("runtime")
        try:
            response.raise_for_status()
            return response.json()["output"]
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            _log.info(
                "live case execution failed",
                extra={"fields": {"status": response.status_code, "agent_id": str(agent_id)}},
            )
            raise ExecutionFailedError(str(response.status_code)) from exc


class EntitlementExecutionLicense:
    def __init__(self, client: EntitlementClient, entitlement: str = "runtime") -> None:
        self._client = client
        self._entitlement = entitlement

    async def active(self, tenant_id: UUID) -> bool:
        try:
            decision = await self._client.decision(tenant_id, self._entitlement)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            _log.warning(
                "licensing unavailable", extra={"fields": {"error_type": type(exc).__name__}}
            )
            raise PortUnavailableError("licensing") from exc
        return decision.active
