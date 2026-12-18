"""MCP use cases: authenticate the caller, discover approved versions, invoke, read run status.

Every HTTP request to the MCP endpoint authenticates again, so a revoked credential or a disabled
channel stops working on the next call. Invocation asks registry and governance again instead of
trusting discovery or the local approval projection.
"""

import asyncio
import logging
import re
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, cast, get_args
from uuid import UUID, uuid4

from agentos_auth import InvalidTokenError, ModuleManifest, TokenVerifier

from agentos_distribution.adapters.db import Store
from agentos_distribution.application.approval_gate import MCP_SCOPE, ApprovalGate
from agentos_distribution.application.errors import (
    DistributionError,
    conflict,
    forbidden,
    not_found,
    unavailable,
)
from agentos_distribution.application.ports import (
    AgentVersion,
    DependencyUnavailableError,
    Entitlements,
    OnBehalfOf,
    Registry,
    RunRequest,
    RunRole,
    RunState,
    Runtime,
)
from agentos_distribution.domain.channels import ChannelState
from agentos_distribution.domain.credentials import (
    CredentialKind,
    hash_token,
    is_local_token,
    is_well_formed,
)
from agentos_distribution.domain.payloads import (
    BoundedOutput,
    InvalidInputSchemaError,
    bound_output,
    json_size,
    validate_arguments,
)
from agentos_distribution.domain.records import ActorType, AuditRecord, InvocationRecord, Outcome
from agentos_distribution.settings import Settings

_log = logging.getLogger("agentos.distribution.mcp")
_RUN_ID = re.compile(r"^run_[0-9a-f]{32}$")
MCP_ACTION = "distribution.mcp.use"
CREDENTIALS_ACTION = "distribution.credentials.manage"
RUN_POLL_SECONDS = 0.5
_PENDING = frozenset({"queued", "running"})
_LAUNCH_NOT_FOUND = frozenset({"not_found", "not_visible", "version_not_found"})
_LAUNCH_NOT_PUBLISHED = frozenset({"version_withdrawn", "no_published_version"})
Clock = Callable[[], datetime]

_DENIALS: dict[str, tuple[int, str, str]] = {
    "credential_invalid": (401, "unauthenticated", "The MCP credential is not valid."),
    "credential_revoked": (401, "unauthenticated", "The MCP credential has been revoked."),
    "credential_expired": (401, "unauthenticated", "The MCP credential has expired."),
    "channel_disabled": (403, "forbidden", "The channel for this credential is disabled."),
    "channel_revoked": (403, "forbidden", "The channel for this credential is revoked."),
}


def utcnow() -> datetime:
    return datetime.now(UTC)


def _denied(reason: str) -> DistributionError:
    status, code, message = _DENIALS[reason]
    return DistributionError(status, code, reason, message)


@dataclass(frozen=True, slots=True)
class Caller:
    tenant_id: UUID
    actor_type: ActorType
    actor_id: UUID
    credential_id: UUID | None = None
    channel_id: UUID | None = None
    pinned: tuple[UUID, int] | None = None
    discovery_only: bool = False
    on_behalf_of: OnBehalfOf | None = None


def _require_run_scope(caller: Caller) -> None:
    """Connection-test credentials go to the endpoint under test, so they may only discover."""
    if caller.discovery_only:
        raise forbidden("credential_scope", "Connection-test credentials can only list agents.")


def _launch_denied(reason: str) -> DistributionError:
    """Registry's launch denials. `not_found` and `not_visible` must look like a missing agent."""
    if reason in _LAUNCH_NOT_FOUND:
        return not_found("Agent version not found.", "agent_version_not_found")
    if reason in _LAUNCH_NOT_PUBLISHED:
        return conflict("version_not_published", "This agent version is not published.")
    return forbidden(reason, "You cannot launch this agent version.")


@dataclass(frozen=True, slots=True)
class DiscoveredAgent:
    agent_id: UUID
    version: int
    name: str
    description: str
    input_schema: dict[str, Any] | None
    input_schema_omitted: bool


@dataclass(frozen=True, slots=True)
class RunView:
    run_id: str
    agent_id: UUID
    version: int
    status: str
    output: BoundedOutput
    error_code: str | None


def bearer_credential(headers: Mapping[str, str]) -> str | None:
    """`Authorization: Bearer <token>`, a bare token in Authorization, or `X-API-Key: <token>`."""
    authorization = (headers.get("authorization") or "").strip()
    if authorization:
        scheme, _, value = authorization.partition(" ")
        if scheme.lower() == "bearer" and value.strip():
            return value.strip()
        return authorization if is_local_token(authorization) else None
    return (headers.get("x-api-key") or "").strip() or None


class McpService:
    def __init__(
        self,
        *,
        store: Store,
        registry: Registry,
        gate: ApprovalGate,
        runtime: Runtime,
        entitlements: Entitlements,
        verifier: TokenVerifier | None,
        manifest: ModuleManifest,
        settings: Settings,
        clock: Clock = utcnow,
    ) -> None:
        self._store = store
        self._registry = registry
        self._gate = gate
        self._runtime = runtime
        self._entitlements = entitlements
        self._verifier = verifier
        self._min_role = manifest.action(MCP_ACTION).min_role
        issuer_role = manifest.action(CREDENTIALS_ACTION).min_role
        if issuer_role not in get_args(RunRole):
            raise ValueError(f"{CREDENTIALS_ACTION} must require a tenant role")
        self._issuer_role = cast(RunRole, issuer_role)
        self._settings = settings
        self._clock = clock

    def _issuer(self, user_id: UUID | None) -> OnBehalfOf | None:
        """Only users holding the credential-management role issue credentials, and a
        credential's runs act for its issuer."""
        return None if user_id is None else OnBehalfOf(user_id, self._issuer_role)

    async def authenticate(self, headers: Mapping[str, str], correlation_id: str | None) -> Caller:
        token = bearer_credential(headers)
        if token is None:
            raise DistributionError(
                401,
                "unauthenticated",
                "credential_missing",
                "Send an Agent OS MCP credential as a bearer token or in the X-API-Key header.",
            )
        if is_local_token(token):
            caller = await self._credential_caller(token, correlation_id)
        else:
            caller = await self._user_caller(token)
        try:
            await self._entitlements.require(caller.tenant_id)
        except DistributionError as exc:
            await self._audit(caller, "mcp.authenticate", _outcome(exc), exc.reason, correlation_id)
            raise
        return caller

    async def _credential_caller(self, token: str, correlation_id: str | None) -> Caller:
        if not self._settings.local_credentials:
            raise DistributionError(
                401,
                "unauthenticated",
                "local_credentials_disabled",
                "Local MCP test credentials are disabled in this environment.",
            )
        if not is_well_formed(token):
            raise _denied("credential_invalid")
        now = self._clock()
        async with self._store.transaction() as repo:
            credential = await repo.credential_by_hash(hash_token(token))
            if credential is None:
                raise _denied("credential_invalid")
            caller = Caller(
                tenant_id=credential.tenant_id,
                actor_type=ActorType.CREDENTIAL,
                actor_id=credential.id,
                credential_id=credential.id,
                channel_id=credential.channel_id,
                discovery_only=credential.kind is CredentialKind.PROBE,
                on_behalf_of=self._issuer(credential.created_by),
            )
            denial = credential.denial(now)
            if denial is None and credential.channel_id is not None:
                channel = await repo.channel(credential.tenant_id, credential.channel_id)
                if channel is None or channel.state is ChannelState.REVOKED:
                    denial = "channel_revoked"
                elif channel.state is ChannelState.DISABLED:
                    denial = "channel_disabled"
                else:
                    caller = replace(caller, pinned=(channel.agent_id, channel.agent_version))
            if denial is None:
                await repo.touch_credential(credential.tenant_id, credential.id, now)
        if denial is not None:
            await self._audit(caller, "mcp.authenticate", Outcome.DENIED, denial, correlation_id)
            raise _denied(denial)
        return caller

    async def _user_caller(self, token: str) -> Caller:
        if self._verifier is None:
            raise DistributionError(
                401, "unauthenticated", "token_invalid", "Your session is invalid or expired."
            )
        try:
            principal = await self._verifier.verify(token)
        except InvalidTokenError as exc:
            raise DistributionError(
                401, "unauthenticated", "token_invalid", "Your session is invalid or expired."
            ) from exc
        if principal.kind != "user" or principal.tenant_id is None:
            raise forbidden("user_session_required", "Use a user session or an MCP credential.")
        if not principal.satisfies(self._min_role) or principal.role is None:
            raise forbidden("role_required", "Your role cannot use the MCP endpoint.")
        return Caller(
            principal.tenant_id,
            ActorType.USER,
            principal.user_id,
            on_behalf_of=OnBehalfOf(principal.user_id, principal.role),
        )

    async def list_agents(
        self, caller: Caller, correlation_id: str | None
    ) -> list[DiscoveredAgent]:
        started = time.monotonic()
        try:
            agents = await self._discover(caller)
        except DistributionError as exc:
            await self._audit(
                caller, "mcp.list_agents", _outcome(exc), exc.reason, correlation_id, started
            )
            raise
        await self._audit(
            caller,
            "mcp.list_agents",
            Outcome.ALLOWED,
            None,
            correlation_id,
            started,
            result_count=len(agents),
        )
        return agents

    async def invoke(
        self,
        caller: Caller,
        agent_id_text: str,
        version: int,
        arguments: dict[str, Any],
        correlation_id: str | None,
    ) -> RunView:
        started = time.monotonic()
        agent_id: UUID | None = None
        input_bytes = json_size(arguments)
        try:
            agent_id = _parse_agent_id(agent_id_text)
            view = await self._invoke(caller, agent_id, version, arguments)
        except DistributionError as exc:
            await self._audit(
                caller,
                "mcp.invoke_agent",
                _outcome(exc),
                exc.reason,
                correlation_id,
                started,
                agent_id=agent_id,
                agent_version=version,
                input_bytes=input_bytes,
            )
            raise
        await self._audit(
            caller,
            "mcp.invoke_agent",
            Outcome.ALLOWED,
            None,
            correlation_id,
            started,
            agent_id=agent_id,
            agent_version=version,
            run_id=view.run_id,
            input_bytes=input_bytes,
            output_bytes=view.output.size_bytes,
        )
        return view

    async def run_status(self, caller: Caller, run_id: str, correlation_id: str | None) -> RunView:
        started = time.monotonic()
        safe_run_id = run_id if _RUN_ID.fullmatch(run_id) else None
        agent: tuple[UUID, int] | None = None
        try:
            _require_run_scope(caller)
            if safe_run_id is None:
                raise not_found("Run not found.", "run_not_found")
            async with self._store.transaction() as repo:
                record = await repo.invocation(caller.tenant_id, safe_run_id)
            if record is None or (record.actor_type, record.actor_id) != (
                caller.actor_type,
                caller.actor_id,
            ):
                raise not_found("Run not found.", "run_not_found")
            agent = (record.agent_id, record.agent_version)
            try:
                state = await self._runtime.run(caller.tenant_id, safe_run_id)
            except DependencyUnavailableError as exc:
                raise unavailable(exc.dependency) from exc
            if state is None:
                raise not_found("Run not found.", "run_not_found")
            view = RunView(
                run_id=state.run_id,
                agent_id=record.agent_id,
                version=record.agent_version,
                status=state.status,
                output=bound_output(state.output, self._settings.max_output_bytes),
                error_code=state.error_code,
            )
        except DistributionError as exc:
            await self._audit(
                caller,
                "mcp.get_run_status",
                _outcome(exc),
                exc.reason,
                correlation_id,
                started,
                agent_id=agent[0] if agent else None,
                agent_version=agent[1] if agent else None,
                run_id=safe_run_id,
            )
            raise
        await self._audit(
            caller,
            "mcp.get_run_status",
            Outcome.ALLOWED,
            None,
            correlation_id,
            started,
            agent_id=view.agent_id,
            agent_version=view.version,
            run_id=view.run_id,
            output_bytes=view.output.size_bytes,
        )
        return view

    async def _discover(self, caller: Caller) -> list[DiscoveredAgent]:
        if caller.pinned is not None:
            candidates = [caller.pinned]
        else:
            async with self._store.transaction() as repo:
                candidates = await repo.distributed_versions(
                    caller.tenant_id, self._settings.max_discovered_agents
                )
        if not candidates:
            return []
        required = await self._gate.required(caller.tenant_id)
        limit = asyncio.Semaphore(8)

        async def check(agent_id: UUID, version: int) -> AgentVersion | None:
            async with limit:
                return await self._exposed_version(caller.tenant_id, agent_id, version, required)

        results = await asyncio.gather(
            *(check(agent_id, version) for agent_id, version in candidates),
            return_exceptions=True,
        )
        found: list[AgentVersion] = []
        for result in results:
            if isinstance(result, DependencyUnavailableError):
                raise unavailable(result.dependency) from result
            if isinstance(result, BaseException):
                raise result
            if result is not None:
                found.append(result)
        agents = [self._describe(item) for item in found]
        return sorted(agents, key=lambda a: (a.name.lower(), str(a.agent_id), a.version))

    async def _exposed_version(
        self, tenant_id: UUID, agent_id: UUID, version: int, required: bool
    ) -> AgentVersion | None:
        found = await self._registry.agent_version(tenant_id, agent_id, version)
        if found is None or found.status != "published":
            return None
        gate = await self._gate.check(
            tenant_id, agent_id, version, scope=MCP_SCOPE, digest=found.digest, required=required
        )
        return found if gate.allowed else None

    def _describe(self, version: AgentVersion) -> DiscoveredAgent:
        too_large = json_size(version.input_schema) > self._settings.max_schema_bytes
        return DiscoveredAgent(
            agent_id=version.agent_id,
            version=version.version,
            name=version.name[:200],
            description=version.description[:1000],
            input_schema=None if too_large else version.input_schema,
            input_schema_omitted=too_large,
        )

    async def _invoke(
        self, caller: Caller, agent_id: UUID, version: int, arguments: dict[str, Any]
    ) -> RunView:
        _require_run_scope(caller)
        on_behalf_of = caller.on_behalf_of
        if on_behalf_of is None:
            raise forbidden("credential_scope", "This credential cannot start runs.")
        if caller.pinned is not None and caller.pinned != (agent_id, version):
            raise forbidden(
                "credential_scope", "This credential is limited to another agent version."
            )
        if caller.pinned is None:
            async with self._store.transaction() as repo:
                exposed = await repo.live_channels_for(caller.tenant_id, agent_id, version)
            if not exposed:
                raise not_found("Agent version not found.", "agent_version_not_found")
        try:
            found = await self._registry.agent_version(caller.tenant_id, agent_id, version)
            if found is None:
                raise not_found("Agent version not found.", "agent_version_not_found")
            if found.status != "published":
                raise conflict("version_not_published", "This agent version is not published.")
            launch = await self._registry.check_launch(
                caller.tenant_id, on_behalf_of, agent_id, version
            )
            if not launch.allowed:
                raise _launch_denied(launch.reason)
            if (launch.version, launch.digest) != (version, found.digest):
                raise DependencyUnavailableError("registry")
            gate = await self._gate.check(
                caller.tenant_id, agent_id, version, scope=MCP_SCOPE, digest=found.digest
            )
            if not gate.allowed:
                raise forbidden(
                    gate.reason, "This agent version is not approved for distribution over MCP."
                )
            try:
                violations = validate_arguments(
                    found.input_schema, arguments, max_bytes=self._settings.max_input_bytes
                )
            except InvalidInputSchemaError as exc:
                raise conflict(
                    "input_schema_invalid", "The agent version's input schema is invalid."
                ) from exc
            if violations:
                raise DistributionError(
                    422,
                    "validation_failed",
                    "input_invalid",
                    "The input does not match the agent version's input schema.",
                    [{"field": v.field, "issue": v.issue} for v in violations],
                )
            run = await self._runtime.start_run(
                RunRequest(
                    tenant_id=caller.tenant_id,
                    agent_id=agent_id,
                    agent_version=version,
                    input=arguments,
                    on_behalf_of=on_behalf_of,
                    idempotency_key=uuid4(),
                )
            )
            if run is None:
                raise not_found("Agent version not found.", "agent_version_not_found")
        except DependencyUnavailableError as exc:
            raise unavailable(exc.dependency) from exc
        async with self._store.transaction() as repo:
            await repo.add_invocation(
                InvocationRecord(
                    id=uuid4(),
                    tenant_id=caller.tenant_id,
                    run_id=run.run_id,
                    agent_id=agent_id,
                    agent_version=version,
                    actor_type=caller.actor_type,
                    actor_id=caller.actor_id,
                    channel_id=caller.channel_id,
                    created_at=self._clock(),
                )
            )
        run = await self._settle(caller.tenant_id, run)
        return RunView(
            run_id=run.run_id,
            agent_id=agent_id,
            version=version,
            status=run.status,
            output=bound_output(run.output, self._settings.max_output_bytes),
            error_code=run.error_code,
        )

    async def _settle(self, tenant_id: UUID, run: RunState) -> RunState:
        """Runtime queues runs: wait up to `run_wait_seconds` for a final state. A slow or
        unreachable runtime is not an error here; the client can poll `get_run_status`."""
        deadline = time.monotonic() + self._settings.run_wait_seconds
        while run.status in _PENDING:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                break
            await asyncio.sleep(min(RUN_POLL_SECONDS, remaining))
            try:
                latest = await self._runtime.run(tenant_id, run.run_id)
            except DependencyUnavailableError:
                break
            if latest is None:
                break
            run = latest
        return run

    async def _audit(
        self,
        caller: Caller,
        action: str,
        outcome: Outcome,
        reason: str | None,
        correlation_id: str | None,
        started: float | None = None,
        **fields: Any,
    ) -> None:
        record = AuditRecord(
            id=uuid4(),
            tenant_id=caller.tenant_id,
            occurred_at=self._clock(),
            actor_type=caller.actor_type,
            actor_id=caller.actor_id,
            action=action,
            outcome=outcome,
            reason=reason,
            channel_id=caller.channel_id,
            credential_id=caller.credential_id,
            correlation_id=correlation_id,
            duration_ms=None if started is None else int((time.monotonic() - started) * 1000),
            **fields,
        )
        async with self._store.transaction() as repo:
            await repo.add_audit(record)
        _log.info(
            "mcp call",
            extra={
                "fields": {
                    "action": action,
                    "outcome": outcome.value,
                    "reason": reason,
                    "tenant_id": str(caller.tenant_id),
                    "actor_type": caller.actor_type.value,
                    "duration_ms": record.duration_ms,
                }
            },
        )


def _outcome(error: DistributionError) -> Outcome:
    return Outcome.FAILED if error.status >= 500 else Outcome.DENIED


def _parse_agent_id(value: str) -> UUID:
    try:
        return UUID(value)
    except ValueError as exc:
        raise DistributionError(
            422,
            "validation_failed",
            "agent_id_invalid",
            "agent_id must be a UUID.",
            [{"field": "agent_id", "issue": "must be a UUID"}],
        ) from exc
