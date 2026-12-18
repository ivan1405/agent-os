from dataclasses import replace
from datetime import UTC, datetime
from uuid import UUID

import pytest

from agentos_distribution.domain.channels import (
    Channel,
    ChannelRuleError,
    ChannelState,
    ChannelType,
    Evidence,
    EvidenceKind,
    SetupStatus,
    affected_by_approval,
    check_external_test_allowed,
    disabled,
    enabled,
    revoked,
    status_after,
    validate_public_url,
    with_settings,
)

NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)
LATER = datetime(2026, 12, 18, 13, 0, tzinfo=UTC)
LOCAL = EvidenceKind.LOCAL_CONNECTION_TEST
EXTERNAL = EvidenceKind.EXTERNAL_CONNECTION_TEST
PUBLICATION = EvidenceKind.PUBLICATION_RECORD


def channel(
    status: SetupStatus = SetupStatus.CONFIGURED,
    state: ChannelState = ChannelState.ACTIVE,
    kind: ChannelType = ChannelType.CLAUDE,
    url: str | None = "https://agents.example.com/mcp/v1",
) -> Channel:
    return Channel(
        id=UUID("5f0c9a52-6f0e-4c1e-9d8a-2a7f4b1c0001"),
        tenant_id=UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01"),
        type=kind,
        agent_id=UUID("7c1e2d3f-0a1b-4c2d-8e3f-4a5b6c7d8e01"),
        agent_version=3,
        display_name="Support triage",
        public_mcp_url=url,
        setup_status=status,
        state=state,
        state_reason=None,
        created_by=UUID("a1000000-0000-4000-8000-000000000002"),
        created_at=NOW,
        updated_at=NOW,
    )


def rule(exc: pytest.ExceptionInfo[ChannelRuleError]) -> str:
    return exc.value.code


def test_passing_local_test_proves_local_verification() -> None:
    assert status_after(channel(), Evidence(LOCAL, True)) is SetupStatus.LOCALLY_VERIFIED


def test_failing_local_test_drops_every_verified_state() -> None:
    assert status_after(channel(SetupStatus.PUBLISHED), Evidence(LOCAL, False)) is (
        SetupStatus.CONFIGURED
    )


def test_passing_local_test_keeps_stronger_evidence() -> None:
    assert status_after(channel(SetupStatus.EXTERNALLY_VERIFIED), Evidence(LOCAL, True)) is (
        SetupStatus.EXTERNALLY_VERIFIED
    )


def test_external_test_needs_local_verification_first() -> None:
    with pytest.raises(ChannelRuleError) as caught:
        status_after(channel(), Evidence(EXTERNAL, True))
    assert rule(caught) == "local_verification_required"


def test_passing_external_test_proves_external_verification() -> None:
    assert status_after(channel(SetupStatus.LOCALLY_VERIFIED), Evidence(EXTERNAL, True)) is (
        SetupStatus.EXTERNALLY_VERIFIED
    )


def test_failing_external_test_leaves_only_local_verification() -> None:
    assert status_after(channel(SetupStatus.PUBLISHED), Evidence(EXTERNAL, False)) is (
        SetupStatus.LOCALLY_VERIFIED
    )


def test_publication_needs_external_verification() -> None:
    with pytest.raises(ChannelRuleError) as caught:
        status_after(channel(SetupStatus.LOCALLY_VERIFIED), Evidence(PUBLICATION, True))
    assert rule(caught) == "external_verification_required"


def test_publication_record_marks_published() -> None:
    assert status_after(channel(SetupStatus.EXTERNALLY_VERIFIED), Evidence(PUBLICATION, True)) is (
        SetupStatus.PUBLISHED
    )


def test_custom_mcp_clients_have_nothing_to_publish_to() -> None:
    custom = channel(SetupStatus.EXTERNALLY_VERIFIED, kind=ChannelType.MCP)
    with pytest.raises(ChannelRuleError) as caught:
        status_after(custom, Evidence(PUBLICATION, True))
    assert rule(caught) == "publication_not_applicable"


@pytest.mark.parametrize("state", [ChannelState.DISABLED, ChannelState.REVOKED])
def test_inactive_channels_gather_no_evidence(state: ChannelState) -> None:
    with pytest.raises(ChannelRuleError) as caught:
        status_after(channel(state=state), Evidence(LOCAL, True))
    assert rule(caught) == "channel_not_active"


def test_reenabling_drops_earlier_verification() -> None:
    paused = disabled(channel(SetupStatus.PUBLISHED), "disabled_by_admin", NOW)
    assert (paused.state, paused.state_reason, paused.setup_status) == (
        ChannelState.DISABLED,
        "disabled_by_admin",
        SetupStatus.PUBLISHED,
    )
    resumed = enabled(paused, LATER)
    assert (resumed.state, resumed.state_reason, resumed.setup_status, resumed.updated_at) == (
        ChannelState.ACTIVE,
        None,
        SetupStatus.CONFIGURED,
        LATER,
    )


def test_disable_and_enable_are_idempotent() -> None:
    active = channel()
    assert enabled(active, LATER) is active
    paused = disabled(active, "disabled_by_admin", NOW)
    assert disabled(paused, "approval_revoked", LATER) is paused


def test_revocation_is_final() -> None:
    gone = revoked(channel(), "revoked_by_admin", NOW)
    assert (gone.state, gone.state_reason) == (ChannelState.REVOKED, "revoked_by_admin")
    assert revoked(gone, "again", LATER) is gone
    for change in (
        lambda: enabled(gone, LATER),
        lambda: disabled(gone, "x", LATER),
        lambda: with_settings(gone, display_name="x", public_mcp_url=None, now=LATER),
    ):
        with pytest.raises(ChannelRuleError) as caught:
            change()
        assert rule(caught) == "channel_revoked"


def test_new_public_url_invalidates_external_evidence() -> None:
    published = channel(SetupStatus.PUBLISHED)
    moved = with_settings(
        published, display_name="Renamed", public_mcp_url="https://new.example.com/mcp", now=LATER
    )
    assert (moved.display_name, moved.setup_status) == ("Renamed", SetupStatus.LOCALLY_VERIFIED)
    renamed = with_settings(
        published, display_name="Renamed", public_mcp_url=published.public_mcp_url, now=LATER
    )
    assert renamed.setup_status is SetupStatus.PUBLISHED


@pytest.mark.parametrize(
    "url",
    [
        "http://agents.example.com/mcp",
        "https://localhost/mcp",
        "https://127.0.0.1:8443/mcp",
        "https://dev.localhost/mcp",
        "https://user:secret@agents.example.com/mcp",
        "https://agents.example.com/mcp?token=abc",
        "https://agents.example.com/mcp#frag",
        "ftp://agents.example.com/mcp",
        "agents.example.com/mcp",
        "https://[::1/mcp",
        "https://agents.example.com:99999/mcp",
        "https://agents.example.com:port/mcp",
        "https://10.0.0.5/mcp",
        "https://169.254.169.254/latest",
        "https://[fd00::1]/mcp",
        "https://identity:8000/mcp",
        "https://registry.internal/mcp",
        "https://a..example.com/mcp",
    ],
)
def test_rejects_urls_that_are_not_public_https(url: str) -> None:
    with pytest.raises(ChannelRuleError) as caught:
        validate_public_url(url)
    assert rule(caught) == "invalid_public_url"


def test_accepts_public_https_url() -> None:
    assert validate_public_url("  https://agents.example.com/mcp/v1 ") == (
        "https://agents.example.com/mcp/v1"
    )


def test_external_calls_are_refused_unless_enabled() -> None:
    with pytest.raises(ChannelRuleError) as caught:
        check_external_test_allowed(
            channel(), external_calls=False, platform_accepts_static_credential=True
        )
    assert rule(caught) == "external_calls_disabled"


def test_oauth_only_platforms_cannot_be_verified_with_local_credentials() -> None:
    with pytest.raises(ChannelRuleError) as caught:
        check_external_test_allowed(
            channel(kind=ChannelType.CHATGPT),
            external_calls=True,
            platform_accepts_static_credential=False,
        )
    assert rule(caught) == "oauth_required"


def test_external_test_needs_a_public_url() -> None:
    with pytest.raises(ChannelRuleError) as caught:
        check_external_test_allowed(
            replace(channel(), public_mcp_url=None),
            external_calls=True,
            platform_accepts_static_credential=True,
        )
    assert rule(caught) == "public_url_required"
    check_external_test_allowed(
        channel(), external_calls=True, platform_accepts_static_credential=True
    )


@pytest.mark.parametrize(
    ("channel_type", "scope", "affected"),
    [
        (ChannelType.CHATGPT, "mcp", True),
        (ChannelType.CLAUDE, "general", True),
        (ChannelType.CLAUDE, "claude", True),
        (ChannelType.CLAUDE, "chatgpt", False),
        (ChannelType.COPILOT, "copilot", True),
        (ChannelType.MCP, "claude", False),
    ],
)
def test_platform_scoped_decisions_affect_only_that_platform(
    channel_type: ChannelType, scope: str, affected: bool
) -> None:
    assert affected_by_approval(channel_type, scope) is affected
