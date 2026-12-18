"""Channel setup rules. Verified setup states change only through recorded evidence."""

import ipaddress
from dataclasses import dataclass, replace
from datetime import datetime
from enum import StrEnum
from urllib.parse import urlsplit
from uuid import UUID


class ChannelType(StrEnum):
    CHATGPT = "chatgpt"
    CLAUDE = "claude"
    COPILOT = "copilot"
    MCP = "mcp"


class SetupStatus(StrEnum):
    CONFIGURED = "configured"
    LOCALLY_VERIFIED = "locally_verified"
    EXTERNALLY_VERIFIED = "externally_verified"
    PUBLISHED = "published"


class ChannelState(StrEnum):
    ACTIVE = "active"
    DISABLED = "disabled"
    REVOKED = "revoked"


class EvidenceKind(StrEnum):
    LOCAL_CONNECTION_TEST = "local_connection_test"
    EXTERNAL_CONNECTION_TEST = "external_connection_test"
    PUBLICATION_RECORD = "publication_record"


_RANK = {
    SetupStatus.CONFIGURED: 0,
    SetupStatus.LOCALLY_VERIFIED: 1,
    SetupStatus.EXTERNALLY_VERIFIED: 2,
    SetupStatus.PUBLISHED: 3,
}


class ChannelRuleError(Exception):
    """A channel operation the rules forbid. `code` is stable; `message` is safe to show."""

    def __init__(self, code: str, message: str) -> None:
        super().__init__(message)
        self.code = code
        self.message = message


@dataclass(frozen=True, slots=True)
class Channel:
    id: UUID
    tenant_id: UUID
    type: ChannelType
    agent_id: UUID
    agent_version: int
    display_name: str
    public_mcp_url: str | None
    setup_status: SetupStatus
    state: ChannelState
    state_reason: str | None
    created_by: UUID
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class Evidence:
    kind: EvidenceKind
    passed: bool


def status_after(channel: Channel, evidence: Evidence) -> SetupStatus:
    """The setup status that the new evidence supports.

    A passing local test proves at most `locally_verified`; a passing external test proves at most
    `externally_verified` and needs local verification first; only a publication record moves a
    channel to `published`. A failing test removes the states it was meant to prove.
    """
    if channel.state is not ChannelState.ACTIVE:
        raise ChannelRuleError("channel_not_active", "Enable the channel before verifying it.")
    current = channel.setup_status
    match evidence.kind:
        case EvidenceKind.LOCAL_CONNECTION_TEST:
            if not evidence.passed:
                return SetupStatus.CONFIGURED
            return _highest(current, SetupStatus.LOCALLY_VERIFIED)
        case EvidenceKind.EXTERNAL_CONNECTION_TEST:
            if _RANK[current] < _RANK[SetupStatus.LOCALLY_VERIFIED]:
                raise ChannelRuleError(
                    "local_verification_required", "Pass a local connection test first."
                )
            if not evidence.passed:
                return SetupStatus.LOCALLY_VERIFIED
            return _highest(current, SetupStatus.EXTERNALLY_VERIFIED)
        case EvidenceKind.PUBLICATION_RECORD:
            if channel.type is ChannelType.MCP:
                raise ChannelRuleError(
                    "publication_not_applicable",
                    "Custom MCP clients have no store or directory to publish to.",
                )
            if _RANK[current] < _RANK[SetupStatus.EXTERNALLY_VERIFIED]:
                raise ChannelRuleError(
                    "external_verification_required",
                    "Record publication only after an external connection test passed.",
                )
            if not evidence.passed:
                raise ChannelRuleError("bad_request", "A publication record cannot fail.")
            return SetupStatus.PUBLISHED


def check_external_test_allowed(
    channel: Channel, *, external_calls: bool, platform_accepts_static_credential: bool
) -> None:
    if not external_calls:
        raise ChannelRuleError(
            "external_calls_disabled",
            "External calls are off. Set AGENTOS_DISTRIBUTION_EXTERNAL_CALLS=true to test the public endpoint.",
        )
    if not platform_accepts_static_credential:
        raise ChannelRuleError(
            "oauth_required",
            "This platform connects only with OAuth or without authentication; Agent OS has no "
            "production OAuth integration yet, so the channel cannot be verified externally.",
        )
    if channel.public_mcp_url is None:
        raise ChannelRuleError(
            "public_url_required", "Set the channel's public HTTPS MCP URL before testing it."
        )


def disabled(channel: Channel, reason: str, now: datetime) -> Channel:
    if channel.state is ChannelState.REVOKED:
        raise ChannelRuleError("channel_revoked", "A revoked channel cannot change.")
    if channel.state is ChannelState.DISABLED:
        return channel
    return replace(channel, state=ChannelState.DISABLED, state_reason=reason, updated_at=now)


def enabled(channel: Channel, now: datetime) -> Channel:
    """Re-enabling drops earlier verification: evidence from before the pause proves nothing now."""
    if channel.state is ChannelState.REVOKED:
        raise ChannelRuleError("channel_revoked", "A revoked channel cannot change.")
    if channel.state is ChannelState.ACTIVE:
        return channel
    return replace(
        channel,
        state=ChannelState.ACTIVE,
        state_reason=None,
        setup_status=SetupStatus.CONFIGURED,
        updated_at=now,
    )


def revoked(channel: Channel, reason: str, now: datetime) -> Channel:
    if channel.state is ChannelState.REVOKED:
        return channel
    return replace(channel, state=ChannelState.REVOKED, state_reason=reason, updated_at=now)


def validate_public_url(url: str) -> str:
    """An externally reachable MCP endpoint: absolute HTTPS, no credentials, query or fragment."""
    try:
        parts = urlsplit(url.strip())
        _ = parts.port
    except ValueError as exc:
        raise ChannelRuleError(
            "invalid_public_url", "The public MCP URL is not a valid URL."
        ) from exc
    host = (parts.hostname or "").lower()
    if parts.scheme != "https" or not host:
        raise ChannelRuleError("invalid_public_url", "The public MCP URL must be an https:// URL.")
    if parts.username or parts.password or parts.query or parts.fragment:
        raise ChannelRuleError(
            "invalid_public_url",
            "The public MCP URL must not contain credentials, a query or a fragment.",
        )
    if not is_public_host(host):
        raise ChannelRuleError(
            "invalid_public_url", "The public MCP URL must be reachable from the internet."
        )
    return parts.geturl()


_NON_PUBLIC_SUFFIXES = (".localhost", ".local", ".internal", ".lan", ".home.arpa")


def is_public_host(host: str) -> bool:
    """A global IP address or a dotted DNS name: never loopback, private or link-local ranges,
    nor single-label service names such as `identity`."""
    try:
        return ipaddress.ip_address(host).is_global
    except ValueError:
        pass
    name = host.rstrip(".")
    labels = name.split(".")
    return len(labels) > 1 and all(labels) and not name.endswith(_NON_PUBLIC_SUFFIXES)


def _highest(current: SetupStatus, proven: SetupStatus) -> SetupStatus:
    return current if _RANK[current] >= _RANK[proven] else proven


MCP_APPROVAL_SCOPES = ("mcp", "general")
"""Approval scopes that allow a version to be distributed over MCP."""


def affected_by_approval(channel_type: ChannelType, scope: str) -> bool:
    """A channel's type is its platform's governance scope. Every channel is served by the MCP
    endpoint, so `mcp` and `general` decisions cover all of them."""
    return scope in MCP_APPROVAL_SCOPES or scope == channel_type.value


def with_settings(
    channel: Channel, *, display_name: str, public_mcp_url: str | None, now: datetime
) -> Channel:
    """A new public URL invalidates external evidence, which was about the old endpoint."""
    if channel.state is ChannelState.REVOKED:
        raise ChannelRuleError("channel_revoked", "A revoked channel cannot change.")
    status = channel.setup_status
    if (
        public_mcp_url != channel.public_mcp_url
        and _RANK[status] > _RANK[SetupStatus.LOCALLY_VERIFIED]
    ):
        status = SetupStatus.LOCALLY_VERIFIED
    return replace(
        channel,
        display_name=display_name,
        public_mcp_url=public_mcp_url,
        setup_status=status,
        updated_at=now,
    )
