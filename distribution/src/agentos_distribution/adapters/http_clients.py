"""Clients for sibling services' internal APIs, shaped by their contracts under contracts/http:
identity's approval requirements, registry's internal agents, versions and access checks,
governance's decisions and runtime's service runs."""

import logging
from typing import Any, Literal
from uuid import UUID

import httpx
from agentos_auth import EntitlementClient, ServiceTokenProvider
from agentos_service_kit import ApiError
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from agentos_distribution.application.errors import DistributionError, unavailable
from agentos_distribution.application.ports import (
    AgentVersion,
    DependencyUnavailableError,
    GovernanceDecision,
    LaunchDecision,
    OnBehalfOf,
    RunRequest,
    RunState,
    RunStatus,
)

_log = logging.getLogger("agentos.distribution.clients")
ANY_OBJECT: dict[str, Any] = {"type": "object"}
"""A version without an input schema accepts any JSON object (runtime's `input`)."""


class _AgentBody(BaseModel):
    """Registry `Agent` (`getInternalAgent`); only the fields MCP discovery shows."""

    model_config = ConfigDict(extra="ignore")

    id: UUID
    tenant_id: UUID
    name: str
    description: str = ""


class _SnapshotBody(BaseModel):
    """The snapshot also holds private instructions, which are never read."""

    model_config = ConfigDict(extra="ignore")

    input_schema: dict[str, Any] | None


class _VersionBody(BaseModel):
    """Registry `InternalVersion` (`getInternalVersion`)."""

    model_config = ConfigDict(extra="ignore")

    agent_id: UUID
    version: int
    tenant_id: UUID
    status: str
    digest: str
    snapshot: _SnapshotBody


class _AccessDecisionBody(BaseModel):
    """Registry `AccessDecision` (`checkAccess`)."""

    model_config = ConfigDict(extra="ignore")

    decision: Literal["allow", "deny"]
    reason: str = Field(max_length=64)
    agent_id: UUID
    version: int | None
    digest: str | None


DECISION_TIMEOUT = 2.0
"""Governance's contract caps request-path decision calls at two seconds."""


class _DecisionBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    allowed: bool
    reason: str = Field(max_length=64)


class _RequirementsBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    required_actions: list[str]


class _RunErrorBody(BaseModel):
    model_config = ConfigDict(extra="ignore")

    code: str = Field(max_length=64)


class _RunBody(BaseModel):
    """Runtime `Run`. Its input and steps are never read."""

    model_config = ConfigDict(extra="ignore")

    id: str
    agent_id: UUID
    agent_version: int
    status: RunStatus
    output: dict[str, Any] | None = None
    error: _RunErrorBody | None = None
    error_code: str | None = Field(default=None, max_length=64)

    def state(self) -> RunState:
        return RunState(
            run_id=self.id,
            agent_id=self.agent_id,
            agent_version=self.agent_version,
            status=self.status,
            output=self.output,
            error_code=self.error.code if self.error is not None else self.error_code,
        )


class _InternalClient:
    def __init__(
        self,
        base_url: str,
        dependency: str,
        tokens: ServiceTokenProvider,
        http: httpx.AsyncClient,
        timeout: float = 5.0,
    ) -> None:
        self._base = base_url.rstrip("/")
        self._dependency = dependency
        self._tokens = tokens
        self._http = http
        self._timeout = timeout

    async def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, str] | None = None,
        body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        read_timeout: float | None = None,
    ) -> httpx.Response | None:
        try:
            auth = await self._tokens.headers()
            response = await self._http.request(
                method,
                f"{self._base}{path}",
                params=params,
                json=body,
                headers={**auth, **(headers or {})},
                timeout=read_timeout or self._timeout,
            )
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            self._warn("dependency call failed", error_type=type(exc).__name__)
            raise DependencyUnavailableError(self._dependency) from exc
        if response.status_code == 404:
            return None
        if response.status_code >= 400:
            self._warn("dependency refused the call", status=response.status_code)
            raise DependencyUnavailableError(self._dependency)
        return response

    def _parse[M: BaseModel](self, model: type[M], response: httpx.Response) -> M:
        try:
            return model.model_validate(response.json())
        except (ValueError, ValidationError) as exc:
            self._warn("dependency answered outside its contract", error_type=type(exc).__name__)
            raise DependencyUnavailableError(self._dependency) from exc

    def _warn(self, message: str, **fields: Any) -> None:
        _log.warning(message, extra={"fields": {"dependency": self._dependency, **fields}})


class RegistryClient(_InternalClient):
    def __init__(self, base_url: str, tokens: ServiceTokenProvider, http: httpx.AsyncClient):
        super().__init__(base_url, "registry", tokens, http)

    async def agent_version(
        self, tenant_id: UUID, agent_id: UUID, version: int
    ) -> AgentVersion | None:
        params = {"tenant_id": str(tenant_id)}
        found = await self._request(
            "GET", f"/internal/v1/agents/{agent_id}/versions/{version}", params=params
        )
        if found is None:
            return None
        body = self._parse(_VersionBody, found)
        described = await self._request("GET", f"/internal/v1/agents/{agent_id}", params=params)
        if described is None:
            return None
        agent = self._parse(_AgentBody, described)
        if (body.agent_id, body.version, body.tenant_id, agent.id, agent.tenant_id) != (
            agent_id,
            version,
            tenant_id,
            agent_id,
            tenant_id,
        ):
            self._warn("dependency answered for another resource")
            raise DependencyUnavailableError(self._dependency)
        schema = body.snapshot.input_schema
        return AgentVersion(
            agent_id=agent_id,
            version=version,
            name=agent.name,
            description=agent.description,
            digest=body.digest,
            status=body.status,
            input_schema=dict(ANY_OBJECT) if schema is None else schema,
        )

    async def check_launch(
        self, tenant_id: UUID, on_behalf_of: OnBehalfOf, agent_id: UUID, version: int
    ) -> LaunchDecision:
        response = await self._request(
            "POST",
            "/internal/v1/access-checks",
            body={
                "tenant_id": str(tenant_id),
                "principal": {"user_id": str(on_behalf_of.user_id), "role": on_behalf_of.role},
                "action": "launch",
                "agent_id": str(agent_id),
                "version": version,
            },
        )
        if response is None:
            raise DependencyUnavailableError(self._dependency)
        body = self._parse(_AccessDecisionBody, response)
        if body.agent_id != agent_id:
            self._warn("dependency answered for another resource")
            raise DependencyUnavailableError(self._dependency)
        return LaunchDecision(
            allowed=body.decision == "allow",
            reason=body.reason,
            version=body.version,
            digest=body.digest,
        )


class GovernanceClient(_InternalClient):
    def __init__(self, base_url: str, tokens: ServiceTokenProvider, http: httpx.AsyncClient):
        super().__init__(base_url, "governance", tokens, http)

    async def decide(
        self,
        tenant_id: UUID,
        agent_id: UUID,
        agent_version: int,
        *,
        action: str,
        scope: str,
        digest: str,
    ) -> GovernanceDecision:
        response = await self._request(
            "POST",
            "/internal/v1/decisions",
            body={
                "tenant_id": str(tenant_id),
                "agent_id": str(agent_id),
                "agent_version": agent_version,
                "action": action,
                "scope": scope,
                "digest": digest,
            },
            read_timeout=DECISION_TIMEOUT,
        )
        if response is None or response.status_code != 200:
            raise DependencyUnavailableError(self._dependency)
        body = self._parse(_DecisionBody, response)
        return GovernanceDecision(allowed=body.allowed, reason=body.reason)


class ApprovalRequirementsClient(_InternalClient):
    """The tenant's Core setting for governed actions, owned by identity."""

    def __init__(self, base_url: str, tokens: ServiceTokenProvider, http: httpx.AsyncClient):
        super().__init__(base_url, "identity", tokens, http)

    async def required_actions(self, tenant_id: UUID) -> frozenset[str]:
        response = await self._request(
            "GET",
            f"/internal/v1/tenants/{tenant_id}/approval-requirements",
            read_timeout=DECISION_TIMEOUT,
        )
        if response is None:
            raise DependencyUnavailableError(self._dependency)
        return frozenset(self._parse(_RequirementsBody, response).required_actions)


class RuntimeClient(_InternalClient):
    def __init__(self, base_url: str, tokens: ServiceTokenProvider, http: httpx.AsyncClient):
        super().__init__(base_url, "runtime", tokens, http)

    async def start_run(self, request: RunRequest) -> RunState | None:
        """`createRunForService`: runtime repeats the access checks for `on_behalf_of` and runs
        the exact version in mode `mcp`."""
        response = await self._request(
            "POST",
            "/internal/v1/runs",
            body={
                "tenant_id": str(request.tenant_id),
                "on_behalf_of": {
                    "user_id": str(request.on_behalf_of.user_id),
                    "role": request.on_behalf_of.role,
                },
                "agent_id": str(request.agent_id),
                "agent_version": request.agent_version,
                "input": request.input,
            },
            headers={"Idempotency-Key": str(request.idempotency_key)},
        )
        if response is None:
            return None
        state = self._parse(_RunBody, response).state()
        if (state.agent_id, state.agent_version) != (request.agent_id, request.agent_version):
            self._warn("dependency answered for another resource")
            raise DependencyUnavailableError(self._dependency)
        return state

    async def run(self, tenant_id: UUID, run_id: str) -> RunState | None:
        response = await self._request(
            "GET", f"/internal/v1/runs/{run_id}", params={"tenant_id": str(tenant_id)}
        )
        return None if response is None else self._parse(_RunBody, response).state()


class LicensingEntitlements:
    """Adapts the shared fail-closed EntitlementClient to distribution's error type."""

    def __init__(self, client: EntitlementClient, entitlement: str) -> None:
        self._client = client
        self._entitlement = entitlement

    async def require(self, tenant_id: UUID) -> None:
        try:
            await self._client.require(tenant_id, self._entitlement)
        except ApiError as exc:
            if exc.status == 403:
                raise DistributionError(
                    403, "module_not_licensed", "module_not_licensed", exc.message
                ) from exc
            raise unavailable("licensing") from exc
