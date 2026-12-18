"""HTTP adapters for registry, governance, licensing and model-gateway.

Registry and governance routes used here are proposed in the PR's contract requests; until they
land, tests use fakes that implement the same ports.
"""

from typing import Any, cast
from uuid import UUID

import httpx
from agentos_auth import EntitlementClient, ServiceTokenProvider

from agentos_runtime.application.ports import (
    Actor,
    AgentNotFound,
    Approval,
    DenyReason,
    DependencyUnavailable,
    LaunchDenied,
    ModelCall,
    ModelFailure,
    ModelResult,
    ToolCall,
)
from agentos_runtime.domain.definition import AgentDefinition, DefinitionError, PublishedVersion
from agentos_runtime.domain.pricing import Tokens
from agentos_runtime.domain.runs import ErrorCode

_REASONS: frozenset[str] = frozenset(
    {"access_denied", "version_withdrawn", "version_not_published", "approval_required"}
)


def _details(response: httpx.Response) -> dict[str, str]:
    try:
        details = response.json().get("error", {}).get("details") or []
    except (ValueError, AttributeError):
        return {}
    return {
        str(item.get("field")): str(item.get("issue")) for item in details if isinstance(item, dict)
    }


class HttpRegistry:
    def __init__(
        self, http: httpx.AsyncClient, base_url: str, tokens: ServiceTokenProvider
    ) -> None:
        self._http = http
        self._base = base_url.rstrip("/")
        self._tokens = tokens

    async def launch(
        self, tenant_id: UUID, agent_id: UUID, version: int, actor: Actor
    ) -> PublishedVersion:
        params = {"tenant_id": str(tenant_id), "user_id": str(actor.user_id), "role": actor.role}
        if actor.service_id:
            params["via"] = actor.service_id
        try:
            response = await self._http.get(
                f"{self._base}/internal/v1/agents/{agent_id}/versions/{version}/launch",
                params=params,
                headers=await self._tokens.headers(),
                timeout=3.0,
            )
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise DependencyUnavailable("registry") from exc
        if response.status_code == 404:
            raise AgentNotFound()
        if response.status_code == 403:
            reason = _details(response).get("agent_version", "access_denied")
            raise LaunchDenied(cast(DenyReason, reason if reason in _REASONS else "access_denied"))
        if response.status_code != 200:
            raise DependencyUnavailable("registry")
        try:
            body = response.json()
            status = body["status"]
            if status != "published":
                raise LaunchDenied(
                    "version_withdrawn" if status == "withdrawn" else "version_not_published"
                )
            definition = dict(body["definition"])
            return PublishedVersion(
                agent_id=UUID(body["agent_id"]),
                version=int(body["version"]),
                digest=str(body["digest"]),
                approval_required=bool(body["approval_required"]),
                definition=AgentDefinition.parse(definition),
                raw_definition=definition,
            )
        except (KeyError, TypeError, ValueError, DefinitionError) as exc:
            raise DependencyUnavailable("registry") from exc


class HttpGovernance:
    def __init__(
        self, http: httpx.AsyncClient, base_url: str, tokens: ServiceTokenProvider
    ) -> None:
        self._http = http
        self._base = base_url.rstrip("/")
        self._tokens = tokens

    async def approval(
        self, tenant_id: UUID, agent_id: UUID, version: int, digest: str
    ) -> Approval:
        try:
            response = await self._http.get(
                f"{self._base}/internal/v1/approvals/decision",
                params={
                    "tenant_id": str(tenant_id),
                    "agent_id": str(agent_id),
                    "agent_version": str(version),
                    "digest": digest,
                },
                headers=await self._tokens.headers(),
                timeout=3.0,
            )
            if response.status_code == 404:
                return Approval("none", None, None)
            response.raise_for_status()
            body = response.json()
            decision = body["decision"]
            if decision not in ("approved", "pending", "rejected", "revoked", "none"):
                raise ValueError("unknown decision")
            return Approval(decision, body.get("agent_version"), body.get("digest"))
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
            raise DependencyUnavailable("governance") from exc


class HttpLicensing:
    def __init__(self, entitlements: EntitlementClient) -> None:
        self._entitlements = entitlements

    async def active(self, tenant_id: UUID, entitlement: str) -> bool:
        try:
            decision = await self._entitlements.decision(tenant_id, entitlement)
        except (httpx.HTTPError, ValueError, KeyError) as exc:
            raise DependencyUnavailable("licensing") from exc
        return decision.active


_PROVIDER_CODES = {
    "not_configured": ErrorCode.MODEL_NOT_CONFIGURED,
    "rate_limited": ErrorCode.PROVIDER_RATE_LIMITED,
    "overloaded": ErrorCode.PROVIDER_UNAVAILABLE,
    "connection": ErrorCode.PROVIDER_UNAVAILABLE,
    "server_error": ErrorCode.PROVIDER_UNAVAILABLE,
    "timeout": ErrorCode.PROVIDER_UNAVAILABLE,
}


def gateway_failure(response: httpx.Response) -> ModelFailure:
    details = _details(response)
    outcome = details.get("provider.outcome")
    processed = False if outcome == "not_processed" else None
    if outcome is None and response.status_code < 500:
        processed = False
    if processed is None:
        return ModelFailure(ErrorCode.PROVIDER_OUTCOME_UNKNOWN, processed=None, retryable=False)
    kind = details.get("provider.error")
    try:
        code = response.json()["error"]["code"]
    except (ValueError, KeyError, TypeError):
        code = None
    if kind is not None:
        error = _PROVIDER_CODES.get(kind, ErrorCode.PROVIDER_REJECTED)
        retryable = details.get("provider.retryable") == "true"
    elif code == "module_not_licensed":
        error, retryable = ErrorCode.LICENSE_REVOKED, False
    elif code == "dependency_unavailable":
        error, retryable = ErrorCode.DEPENDENCY_UNAVAILABLE, True
    else:
        error, retryable = ErrorCode.INTERNAL_ERROR, False
    return ModelFailure(error, processed=False, retryable=retryable)


class HttpModelGateway:
    def __init__(
        self, http: httpx.AsyncClient, base_url: str, tokens: ServiceTokenProvider
    ) -> None:
        self._http = http
        self._url = f"{base_url.rstrip('/')}/internal/v1/completions"
        self._tokens = tokens

    async def complete(self, call: ModelCall) -> ModelResult:
        try:
            headers = await self._tokens.headers()
        except (httpx.HTTPError, KeyError, ValueError) as exc:
            raise ModelFailure(
                ErrorCode.DEPENDENCY_UNAVAILABLE, processed=False, retryable=True
            ) from exc
        body: dict[str, Any] = {
            "tenant_id": str(call.tenant_id),
            "request_id": call.request_id,
            "provider": call.provider,
            "model": call.model,
            "instructions": call.instructions,
            "messages": call.messages,
            "tools": call.tools,
            "max_output_tokens": call.max_output_tokens,
            "timeout_ms": call.timeout_ms,
        }
        try:
            response = await self._http.post(
                self._url, json=body, headers=headers, timeout=call.timeout_ms / 1000 + 5
            )
        except (httpx.ConnectError, httpx.ConnectTimeout, httpx.PoolTimeout) as exc:
            raise ModelFailure(
                ErrorCode.PROVIDER_UNAVAILABLE, processed=False, retryable=True
            ) from exc
        except httpx.HTTPError as exc:
            raise ModelFailure(
                ErrorCode.PROVIDER_OUTCOME_UNKNOWN, processed=None, retryable=False
            ) from exc
        if response.status_code != 200:
            raise gateway_failure(response)
        try:
            data = response.json()
            usage = data["usage"]
            output = data["output"]
            return ModelResult(
                provider=str(data["provider"]),
                model=str(data["model"]),
                simulated=bool(data["simulated"]),
                text=output["text"],
                tool_calls=[
                    ToolCall(str(c["call_id"]), str(c["name"]), dict(c["arguments"]))
                    for c in output["tool_calls"]
                ],
                stop_reason=str(data["stop_reason"]),
                tokens=Tokens(
                    input_uncached=int(usage["input_uncached"]),
                    cache_read=int(usage["cache_read"]),
                    cache_write=int(usage["cache_write"]),
                    output=int(usage["output"]),
                    reasoning=usage.get("reasoning"),
                )
                if usage
                else None,
                latency_ms=int(data["latency_ms"]),
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise ModelFailure(
                ErrorCode.PROVIDER_OUTCOME_UNKNOWN, processed=None, retryable=False
            ) from exc
