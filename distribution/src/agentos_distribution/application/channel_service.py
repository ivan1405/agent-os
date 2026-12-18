"""Channel setup per tenant and agent version, local test credentials and the audit trail."""

import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Literal
from urllib.parse import urlsplit
from uuid import UUID, uuid4

from agentos_auth import Principal
from agentos_messaging import EventEnvelope, durable_name
from agentos_service_kit import current_correlation_id

from agentos_distribution.adapters.db import DuplicateError, Store
from agentos_distribution.application.approval_gate import DISTRIBUTE, MCP_SCOPE, ApprovalGate
from agentos_distribution.application.cursors import CursorCodec
from agentos_distribution.application.errors import (
    DistributionError,
    conflict,
    forbidden,
    not_found,
    precondition,
    unavailable,
)
from agentos_distribution.application.mcp_service import Clock, utcnow
from agentos_distribution.application.ports import (
    AgentVersion,
    ConnectionProbe,
    DependencyUnavailableError,
    Registry,
)
from agentos_distribution.domain import channels as rules
from agentos_distribution.domain.catalog import PROFILES, ChannelProfile
from agentos_distribution.domain.channels import (
    Channel,
    ChannelRuleError,
    ChannelState,
    ChannelType,
    Evidence,
    EvidenceKind,
    SetupStatus,
)
from agentos_distribution.domain.credentials import Credential, CredentialKind, issue_token
from agentos_distribution.domain.records import ActorType, AuditRecord, EvidenceRecord, Outcome
from agentos_distribution.settings import Settings

APPROVAL_CONSUMER = durable_name("distribution", "approval.decided.v1")
PROBE_TTL = timedelta(minutes=2)
EVIDENCE_SHOWN = 20
_ENVIRONMENT_RULES = {
    "external_calls_disabled",
    "oauth_required",
    "public_url_required",
    "local_credentials_disabled",
}
_log = logging.getLogger("agentos.distribution.channels")

TestTarget = Literal["local", "external"]


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class ChannelDetail:
    channel: Channel
    profile: ChannelProfile
    evidence: list[EvidenceRecord]


@dataclass(frozen=True, slots=True)
class IssuedCredential:
    credential: Credential
    token: str


def _rule_error(exc: ChannelRuleError, field: str = "public_mcp_url") -> DistributionError:
    if exc.code in _ENVIRONMENT_RULES:
        return precondition(exc.code, exc.message)
    if exc.code == "invalid_public_url":
        return DistributionError(
            422,
            "validation_failed",
            exc.code,
            exc.message,
            [{"field": field, "issue": exc.message}],
        )
    return conflict(exc.code, exc.message)


def _tenant(principal: Principal) -> UUID:
    if principal.kind != "user" or principal.tenant_id is None:
        raise forbidden("user_session_required", "Sign in to a workspace to manage channels.")
    return principal.tenant_id


class ChannelService:
    def __init__(
        self,
        *,
        store: Store,
        registry: Registry,
        gate: ApprovalGate,
        probe: ConnectionProbe,
        settings: Settings,
        cursors: CursorCodec,
        clock: Clock = utcnow,
    ) -> None:
        self._store = store
        self._registry = registry
        self._gate = gate
        self._probe = probe
        self._settings = settings
        self._cursors = cursors
        self._clock = clock

    async def create(
        self,
        principal: Principal,
        *,
        channel_type: ChannelType,
        agent_id: UUID,
        agent_version: int,
        display_name: str,
        public_mcp_url: str | None,
    ) -> Channel:
        tenant_id = _tenant(principal)
        url = self._public_url(public_mcp_url)
        try:
            version = await self._registry.agent_version(tenant_id, agent_id, agent_version)
        except DependencyUnavailableError as exc:
            raise unavailable(exc.dependency) from exc
        if version is None:
            raise not_found("Agent version not found.", "agent_version_not_found")
        now = self._clock()
        channel = Channel(
            id=uuid4(),
            tenant_id=tenant_id,
            type=channel_type,
            agent_id=agent_id,
            agent_version=agent_version,
            display_name=display_name.strip(),
            public_mcp_url=url,
            setup_status=SetupStatus.CONFIGURED,
            state=ChannelState.ACTIVE,
            state_reason=None,
            created_by=principal.user_id,
            created_at=now,
            updated_at=now,
        )
        await self._require_approval(channel, MCP_SCOPE, version)
        async with self._store.transaction() as repo:
            try:
                await repo.add_channel(channel)
            except DuplicateError as exc:
                raise conflict(
                    "channel_exists",
                    "This agent version already has a channel of this type; revoke it first.",
                ) from exc
            await repo.add_audit(self._audit(principal, "channel.configured", channel=channel))
        return channel

    async def detail(self, principal: Principal, channel_id: UUID) -> ChannelDetail:
        tenant_id = _tenant(principal)
        async with self._store.transaction() as repo:
            channel = await repo.channel(tenant_id, channel_id)
            if channel is None:
                raise not_found("Channel not found.", "channel_not_found")
            evidence = await repo.evidence(tenant_id, channel_id, EVIDENCE_SHOWN)
        return ChannelDetail(channel, PROFILES[channel.type], evidence)

    async def list_channels(
        self, principal: Principal, *, cursor: str | None, limit: int, agent_id: UUID | None
    ) -> Page[Channel]:
        tenant_id = _tenant(principal)
        listing = f"channels:{agent_id or '*'}"
        after = self._cursors.decode(cursor, tenant_id, listing) if cursor else None
        async with self._store.transaction() as repo:
            items = await repo.channels(tenant_id, after=after, limit=limit + 1, agent_id=agent_id)
        return self._page(items, limit, tenant_id, listing, lambda c: (c.created_at, c.id))

    async def update(
        self,
        principal: Principal,
        channel_id: UUID,
        *,
        display_name: str | None,
        public_mcp_url: str | None,
        public_mcp_url_set: bool,
    ) -> Channel:
        url = self._public_url(public_mcp_url) if public_mcp_url_set else None

        def change(channel: Channel, now: datetime) -> Channel:
            return rules.with_settings(
                channel,
                display_name=display_name.strip() if display_name else channel.display_name,
                public_mcp_url=url if public_mcp_url_set else channel.public_mcp_url,
                now=now,
            )

        return await self._transition(principal, channel_id, "channel.updated", change)

    async def disable(self, principal: Principal, channel_id: UUID) -> Channel:
        return await self._transition(
            principal,
            channel_id,
            "channel.disabled",
            lambda channel, now: rules.disabled(channel, "disabled_by_admin", now),
        )

    async def enable(self, principal: Principal, channel_id: UUID) -> Channel:
        tenant_id = _tenant(principal)
        async with self._store.transaction() as repo:
            current = await repo.channel(tenant_id, channel_id)
        if current is None:
            raise not_found("Channel not found.", "channel_not_found")
        if current.state is ChannelState.DISABLED:
            await self._require_approval(current, MCP_SCOPE)
        return await self._transition(principal, channel_id, "channel.enabled", rules.enabled)

    async def revoke(self, principal: Principal, channel_id: UUID) -> Channel:
        return await self._transition(
            principal,
            channel_id,
            "channel.revoked",
            lambda channel, now: rules.revoked(channel, "revoked_by_admin", now),
            revoke_credentials=True,
        )

    async def test(
        self, principal: Principal, channel_id: UUID, target: TestTarget
    ) -> tuple[Channel, EvidenceRecord]:
        tenant_id = _tenant(principal)
        async with self._store.transaction() as repo:
            channel = await repo.channel(tenant_id, channel_id)
        if channel is None:
            raise not_found("Channel not found.", "channel_not_found")
        kind, url = self._test_target(channel, target)
        if kind is EvidenceKind.EXTERNAL_CONNECTION_TEST:
            await self._require_approval(channel, channel.type.value)
        issued = issue_token()
        now = self._clock()
        probe_credential = Credential(
            id=uuid4(),
            tenant_id=tenant_id,
            name="connection test",
            kind=CredentialKind.PROBE,
            display_prefix=issued.display_prefix,
            channel_id=channel.id,
            created_by=principal.user_id,
            created_at=now,
            expires_at=now + PROBE_TTL,
            revoked_at=None,
            last_used_at=None,
        )
        async with self._store.transaction() as repo:
            await repo.add_credential(probe_credential, issued.token_hash)
        try:
            result = await self._probe.probe(
                url,
                issued.token,
                channel.agent_id,
                channel.agent_version,
                public=kind is EvidenceKind.EXTERNAL_CONNECTION_TEST,
            )
        finally:
            async with self._store.transaction() as repo:
                await repo.revoke_credential(tenant_id, probe_credential.id, self._clock())
        recorded_at = self._clock()
        async with self._store.transaction() as repo:
            current = await repo.channel(tenant_id, channel_id, for_update=True)
            if current is None:
                raise not_found("Channel not found.", "channel_not_found")
            if kind is EvidenceKind.EXTERNAL_CONNECTION_TEST and current.public_mcp_url != url:
                raise conflict(
                    "channel_changed",
                    "The public MCP URL changed during the test. Run the test again.",
                )
            try:
                status = rules.status_after(current, Evidence(kind, result.passed))
            except ChannelRuleError as exc:
                raise _rule_error(exc) from exc
            updated = replace(current, setup_status=status, updated_at=recorded_at)
            record = EvidenceRecord(
                id=uuid4(),
                tenant_id=tenant_id,
                channel_id=channel_id,
                kind=kind,
                passed=result.passed,
                reason=result.reason,
                status_before=current.setup_status,
                status_after=status,
                recorded_by=principal.user_id,
                recorded_at=recorded_at,
                details={
                    "target": target,
                    "endpoint_host": "local" if target == "local" else urlsplit(url).hostname,
                    "tools": list(result.tool_names),
                    "agent_listed": result.agent_listed,
                    "duration_ms": result.duration_ms,
                },
            )
            await repo.update_channel(updated)
            await repo.add_evidence(record)
            await repo.add_audit(
                self._audit(
                    principal,
                    "channel.tested",
                    channel=updated,
                    outcome=Outcome.ALLOWED if result.passed else Outcome.FAILED,
                    reason=result.reason,
                )
            )
        return updated, record

    async def record_publication(
        self, principal: Principal, channel_id: UUID, reference_url: str
    ) -> tuple[Channel, EvidenceRecord]:
        tenant_id = _tenant(principal)
        try:
            reference = rules.validate_public_url(reference_url)
        except ChannelRuleError as exc:
            raise _rule_error(exc, "reference_url") from exc
        async with self._store.transaction() as repo:
            channel = await repo.channel(tenant_id, channel_id)
        if channel is None:
            raise not_found("Channel not found.", "channel_not_found")
        try:
            rules.status_after(channel, Evidence(EvidenceKind.PUBLICATION_RECORD, passed=True))
        except ChannelRuleError as exc:
            raise _rule_error(exc) from exc
        await self._require_approval(channel, channel.type.value)
        now = self._clock()
        async with self._store.transaction() as repo:
            current = await repo.channel(tenant_id, channel_id, for_update=True)
            if current is None:
                raise not_found("Channel not found.", "channel_not_found")
            try:
                status = rules.status_after(
                    current, Evidence(EvidenceKind.PUBLICATION_RECORD, passed=True)
                )
            except ChannelRuleError as exc:
                raise _rule_error(exc) from exc
            updated = replace(current, setup_status=status, updated_at=now)
            record = EvidenceRecord(
                id=uuid4(),
                tenant_id=tenant_id,
                channel_id=channel_id,
                kind=EvidenceKind.PUBLICATION_RECORD,
                passed=True,
                reason=None,
                status_before=current.setup_status,
                status_after=status,
                recorded_by=principal.user_id,
                recorded_at=now,
                details={"reference_url": reference, "attested": True, "verified": False},
            )
            await repo.update_channel(updated)
            await repo.add_evidence(record)
            await repo.add_audit(
                self._audit(principal, "channel.publication_recorded", channel=updated)
            )
        return updated, record

    async def issue_credential(
        self,
        principal: Principal,
        *,
        name: str,
        channel_id: UUID | None,
        ttl_days: int | None,
    ) -> IssuedCredential:
        tenant_id = _tenant(principal)
        if not self._settings.local_credentials:
            raise precondition(
                "local_credentials_disabled",
                "Local MCP test credentials are disabled in this environment.",
            )
        issued = issue_token()
        now = self._clock()
        credential = Credential(
            id=uuid4(),
            tenant_id=tenant_id,
            name=name.strip(),
            kind=CredentialKind.LOCAL_TEST,
            display_prefix=issued.display_prefix,
            channel_id=channel_id,
            created_by=principal.user_id,
            created_at=now,
            expires_at=now + timedelta(days=ttl_days or self._settings.credential_ttl_days),
            revoked_at=None,
            last_used_at=None,
        )
        async with self._store.transaction() as repo:
            channel = None
            if channel_id is not None:
                channel = await repo.channel(tenant_id, channel_id)
                if channel is None:
                    raise not_found("Channel not found.", "channel_not_found")
                if channel.state is ChannelState.REVOKED:
                    raise conflict("channel_revoked", "A revoked channel cannot get credentials.")
            await repo.add_credential(credential, issued.token_hash)
            await repo.add_audit(
                self._audit(
                    principal, "credential.issued", channel=channel, credential_id=credential.id
                )
            )
        return IssuedCredential(credential, issued.token)

    async def credentials(
        self, principal: Principal, *, cursor: str | None, limit: int
    ) -> Page[Credential]:
        tenant_id = _tenant(principal)
        after = self._cursors.decode(cursor, tenant_id, "credentials") if cursor else None
        async with self._store.transaction() as repo:
            items = await repo.credentials(tenant_id, after=after, limit=limit + 1)
        return self._page(items, limit, tenant_id, "credentials", lambda c: (c.created_at, c.id))

    async def revoke_credential(self, principal: Principal, credential_id: UUID) -> Credential:
        tenant_id = _tenant(principal)
        async with self._store.transaction() as repo:
            credential = await repo.credential(tenant_id, credential_id)
            if credential is None or credential.kind is not CredentialKind.LOCAL_TEST:
                raise not_found("Credential not found.", "credential_not_found")
            if credential.revoked_at is None:
                now = self._clock()
                await repo.revoke_credential(tenant_id, credential_id, now)
                await repo.add_audit(
                    self._audit(principal, "credential.revoked", credential_id=credential_id)
                )
                credential = replace(credential, revoked_at=now)
        return credential

    async def audit_trail(
        self, principal: Principal, *, cursor: str | None, limit: int, action: str | None
    ) -> Page[AuditRecord]:
        tenant_id = _tenant(principal)
        listing = f"audit:{action or '*'}"
        after = self._cursors.decode(cursor, tenant_id, listing) if cursor else None
        async with self._store.transaction() as repo:
            items = await repo.audit(tenant_id, after=after, limit=limit + 1, action=action)
        return self._page(items, limit, tenant_id, listing, lambda a: (a.occurred_at, a.id))

    async def on_approval_decided(self, envelope: EventEnvelope) -> None:
        """Project approval decisions; a rejection or revocation disables live channels."""
        tenant_id = envelope.tenant_id
        data = envelope.data
        try:
            agent_id = UUID(str(data["agent_id"]))
            version = int(data["agent_version"])
            decision = str(data["decision"])
            approval_id = UUID(str(data["approval_id"]))
            scope = str(data.get("scope") or "general")
            action = data.get("action")
        except (KeyError, TypeError, ValueError):
            _log.error(
                "discarding malformed approval decision",
                extra={"fields": {"event_id": str(envelope.id)}},
            )
            return
        if tenant_id is None or decision not in {"approved", "rejected", "revoked"}:
            return
        if action not in (None, DISTRIBUTE):
            return
        now = self._clock()
        async with self._store.transaction() as repo:
            if not await repo.claim_event(envelope, APPROVAL_CONSUMER):
                return
            latest = await repo.record_approval(
                tenant_id=tenant_id,
                agent_id=agent_id,
                agent_version=version,
                scope=scope,
                decision=decision,
                approval_id=approval_id,
                decided_at=envelope.occurred_at,
                now=now,
            )
            if decision == "approved" or not latest:
                return
            live = await repo.live_channels_for(tenant_id, agent_id, version, for_update=True)
            for channel in live:
                if not rules.affected_by_approval(channel.type, scope):
                    continue
                updated = rules.disabled(channel, f"approval_{decision}", now)
                await repo.update_channel(updated)
                await repo.add_audit(
                    AuditRecord(
                        id=uuid4(),
                        tenant_id=tenant_id,
                        occurred_at=now,
                        actor_type=ActorType.SYSTEM,
                        actor_id=None,
                        action="channel.disabled",
                        outcome=Outcome.ALLOWED,
                        reason=f"approval_{decision}",
                        agent_id=agent_id,
                        agent_version=version,
                        channel_id=channel.id,
                        correlation_id=envelope.correlation_id,
                    )
                )

    async def _transition(
        self,
        principal: Principal,
        channel_id: UUID,
        action: str,
        change: Callable[[Channel, datetime], Channel],
        *,
        revoke_credentials: bool = False,
    ) -> Channel:
        tenant_id = _tenant(principal)
        now = self._clock()
        async with self._store.transaction() as repo:
            current = await repo.channel(tenant_id, channel_id, for_update=True)
            if current is None:
                raise not_found("Channel not found.", "channel_not_found")
            try:
                updated = change(current, now)
            except ChannelRuleError as exc:
                raise _rule_error(exc) from exc
            if updated != current:
                await repo.update_channel(updated)
                await repo.add_audit(self._audit(principal, action, channel=updated))
            if revoke_credentials:
                await repo.revoke_channel_credentials(tenant_id, channel_id, now)
        return updated

    async def _require_approval(
        self, channel: Channel, scope: str, version: AgentVersion | None = None
    ) -> None:
        """Exposing a version over MCP (scope `mcp`) or on a platform (its channel type) needs
        governance approval when the tenant requires it."""
        if version is None:
            try:
                version = await self._registry.agent_version(
                    channel.tenant_id, channel.agent_id, channel.agent_version
                )
            except DependencyUnavailableError as exc:
                raise unavailable(exc.dependency) from exc
        if version is None or version.status != "published":
            raise conflict(
                "version_not_published",
                "Publish this agent version before exposing it on a platform.",
            )
        gate = await self._gate.check(
            channel.tenant_id,
            channel.agent_id,
            channel.agent_version,
            scope=scope,
            digest=version.digest,
        )
        if not gate.allowed:
            where = "over MCP" if scope == MCP_SCOPE else f"on {PROFILES[channel.type].label}"
            raise forbidden(
                gate.reason,
                f"This agent version is not approved for distribution {where}.",
                [{"field": "agent_version", "issue": gate.reason}],
            )

    def _test_target(self, channel: Channel, target: TestTarget) -> tuple[EvidenceKind, str]:
        try:
            if channel.state is not ChannelState.ACTIVE:
                raise ChannelRuleError(
                    "channel_not_active", "Enable the channel before testing it."
                )
            if not self._settings.local_credentials:
                raise ChannelRuleError(
                    "local_credentials_disabled",
                    "Connection tests use a short-lived local credential, which is disabled here.",
                )
            if target == "local":
                return EvidenceKind.LOCAL_CONNECTION_TEST, self._settings.local_mcp_url
            rules.check_external_test_allowed(
                channel,
                external_calls=self._settings.external_calls,
                platform_accepts_static_credential=PROFILES[channel.type].accepts_static_credential,
            )
        except ChannelRuleError as exc:
            raise _rule_error(exc) from exc
        assert channel.public_mcp_url is not None
        return EvidenceKind.EXTERNAL_CONNECTION_TEST, channel.public_mcp_url

    def _public_url(self, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        try:
            return rules.validate_public_url(value)
        except ChannelRuleError as exc:
            raise _rule_error(exc) from exc

    def _page[T](
        self,
        items: list[T],
        limit: int,
        tenant_id: UUID,
        listing: str,
        key: Callable[[T], tuple[datetime, UUID]],
    ) -> Page[T]:
        if len(items) <= limit:
            return Page(items, None)
        at, item_id = key(items[limit - 1])
        return Page(items[:limit], self._cursors.encode(tenant_id, listing, at, item_id))

    def _audit(
        self,
        principal: Principal,
        action: str,
        *,
        channel: Channel | None = None,
        credential_id: UUID | None = None,
        outcome: Outcome = Outcome.ALLOWED,
        reason: str | None = None,
    ) -> AuditRecord:
        return AuditRecord(
            id=uuid4(),
            tenant_id=_tenant(principal),
            occurred_at=self._clock(),
            actor_type=ActorType.USER,
            actor_id=principal.user_id,
            action=action,
            outcome=outcome,
            reason=reason,
            agent_id=channel.agent_id if channel else None,
            agent_version=channel.agent_version if channel else None,
            channel_id=channel.id if channel else None,
            credential_id=credential_id,
            correlation_id=current_correlation_id(),
        )
