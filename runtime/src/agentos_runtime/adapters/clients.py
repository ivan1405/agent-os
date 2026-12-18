"""HTTP adapters for registry, identity (approval requirements), governance, licensing and
model-gateway.

The registry launch route and identity's approval requirements are proposed in the PR's contract
requests; until they land, tests use fakes that implement the same ports.
"""

import json
from collections.abc import Mapping
from typing import Any
from uuid import UUID

import httpx
from agentos_auth import EntitlementClient, ServiceTokenProvider

from agentos_runtime.application.ports import (
    Actor,
    AgentNotFound,
    Decision,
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
    """Registry's internal API (`contracts/http/registry/v1/openapi.yaml`, workstream B): a launch
    access check for the exact version on behalf of the user, then the immutable snapshot.
    A service acting alone (evaluations) has no user to check; it still needs a published
    native version of the tenant (contract request: service principals in access checks)."""

    def __init__(
        self, http: httpx.AsyncClient, base_url: str, tokens: ServiceTokenProvider
    ) -> None:
        self._http = http
        self._base = f"{base_url.rstrip('/')}/internal/v1"
        self._tokens = tokens

    async def launch(
        self, tenant_id: UUID, agent_id: UUID, version: int, actor: Actor
    ) -> PublishedVersion:
        digest = None
        if actor.user_id is not None:
            digest = await self._check(tenant_id, agent_id, version, actor)
        try:
            response = await self._http.get(
                f"{self._base}/agents/{agent_id}/versions/{version}",
                params={"tenant_id": str(tenant_id)},
                headers=await self._tokens.headers(),
                timeout=3.0,
            )
        except httpx.HTTPError as exc:
            raise DependencyUnavailable("registry") from exc
        if response.status_code == 404:
            raise AgentNotFound()
        if response.status_code != 200:
            raise DependencyUnavailable("registry")
        try:
            body = response.json()
            same = (body["tenant_id"], body["agent_id"], body["version"]) == (
                str(tenant_id),
                str(agent_id),
                version,
            )
            if not same or (digest is not None and body["digest"] != digest):
                raise ValueError("registry answered for another version")
            snapshot = dict(body["snapshot"])
            if body["status"] != "published":
                raise LaunchDenied(
                    "version_withdrawn"
                    if body["status"] == "withdrawn"
                    else "version_not_published"
                )
            if body["kind"] != "native":
                raise LaunchDenied("access_denied")
            return PublishedVersion(
                agent_id=agent_id,
                version=version,
                digest=str(body["digest"]),
                definition=AgentDefinition.parse(snapshot),
                raw_definition=snapshot,
            )
        except (KeyError, TypeError, ValueError, DefinitionError) as exc:
            raise DependencyUnavailable("registry") from exc

    async def _check(self, tenant_id: UUID, agent_id: UUID, version: int, actor: Actor) -> str:
        """`POST /internal/v1/access-checks` (action `launch`); returns the allowed digest."""
        query = {
            "tenant_id": str(tenant_id),
            "principal": {"user_id": str(actor.user_id), "role": actor.role},
            "action": "launch",
            "agent_id": str(agent_id),
            "version": version,
        }
        try:
            response = await self._http.post(
                f"{self._base}/access-checks",
                json=query,
                headers=await self._tokens.headers(),
                timeout=3.0,
            )
            if response.status_code != 200:
                raise ValueError("access check failed")
            body = response.json()
            decision, reason = body["decision"], body["reason"]
            if decision == "allow" and body["version"] == version:
                return str(body["digest"])
            if decision != "deny":
                raise ValueError("unexpected decision")
        except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
            raise DependencyUnavailable("registry") from exc
        if reason in ("not_found", "not_visible"):
            raise AgentNotFound()
        raise LaunchDenied(_DENIALS.get(reason, "access_denied"))


_DENIALS: dict[str, DenyReason] = {
    "version_withdrawn": "version_withdrawn",
    "version_not_found": "version_not_published",
    "no_published_version": "version_not_published",
}


class HttpApprovalRequirements:
    """Core setting `GET {identity}/internal/v1/tenants/{id}/approval-requirements`."""

    def __init__(
        self, http: httpx.AsyncClient, identity_url: str, tokens: ServiceTokenProvider
    ) -> None:
        self._http = http
        self._base = f"{identity_url.rstrip('/')}/internal/v1/tenants"
        self._tokens = tokens

    async def required_actions(self, tenant_id: UUID) -> frozenset[str]:
        try:
            response = await self._http.get(
                f"{self._base}/{tenant_id}/approval-requirements",
                headers=await self._tokens.headers(),
                timeout=2.0,
            )
            response.raise_for_status()
            actions = response.json()["required_actions"]
            if not isinstance(actions, list):
                raise TypeError("required_actions must be a list")
        except (httpx.HTTPError, KeyError, ValueError, TypeError) as exc:
            raise DependencyUnavailable("identity") from exc
        return frozenset(str(action) for action in actions)


class StaticApprovalRequirements:
    """Local stand-in for Core's setting until identity serves it. Development only."""

    def __init__(self, required: Mapping[UUID, frozenset[str]]) -> None:
        self._required = dict(required)

    @classmethod
    def parse(cls, raw: str) -> "StaticApprovalRequirements":
        data = json.loads(raw or "{}")
        if not isinstance(data, dict):
            raise ValueError("static approval requirements must be a JSON object")
        return cls({UUID(k): frozenset(map(str, v)) for k, v in data.items()})

    async def required_actions(self, tenant_id: UUID) -> frozenset[str]:
        return self._required.get(tenant_id, frozenset())


class HttpGovernance:
    """`POST {governance}/internal/v1/decisions`; only `200` with `allowed: true` allows."""

    def __init__(
        self, http: httpx.AsyncClient, base_url: str, tokens: ServiceTokenProvider
    ) -> None:
        self._http = http
        self._url = f"{base_url.rstrip('/')}/internal/v1/decisions"
        self._tokens = tokens

    async def decide(
        self, tenant_id: UUID, agent_id: UUID, version: int, *, action: str, digest: str
    ) -> Decision:
        query = {
            "tenant_id": str(tenant_id),
            "agent_id": str(agent_id),
            "agent_version": version,
            "action": action,
            "digest": digest,
        }
        try:
            response = await self._http.post(
                self._url, json=query, headers=await self._tokens.headers(), timeout=2.0
            )
            response.raise_for_status()
            body = response.json()
            allowed = body["allowed"]
            if response.status_code != 200 or not isinstance(allowed, bool):
                raise ValueError("unexpected decision")
            return Decision(allowed, str(body.get("reason") or "denied"))
        except (httpx.HTTPError, KeyError, ValueError, TypeError, AttributeError) as exc:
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
                    input_uncached=_count(usage["input_uncached"]),
                    cache_read=_count(usage["cache_read"]),
                    cache_write=_count(usage["cache_write"]),
                    output=_count(usage["output"]),
                    reasoning=_count(usage.get("reasoning")),
                )
                if usage
                else None,
                latency_ms=int(data["latency_ms"]),
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise ModelFailure(
                ErrorCode.PROVIDER_OUTCOME_UNKNOWN, processed=None, retryable=False
            ) from exc


def _count(value: object) -> int | None:
    """A reported token count, or None when the provider did not report the category."""
    if value is None:
        return None
    if not isinstance(value, int) or isinstance(value, bool) or value < 0:
        raise TypeError("token counts are non-negative integers")
    return value
