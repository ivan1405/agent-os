from datetime import UTC, datetime
from uuid import UUID

import pytest

from agentos_registry.domain.access import Reason, decide, effective_access
from agentos_registry.domain.model import (
    AccessAction,
    Actor,
    Agent,
    AgentKind,
    Grant,
    GrantPermission,
    Lifecycle,
    Provenance,
    ProvenanceSource,
    Version,
    VersionStatus,
    Visibility,
)
from tests.conftest import ADA, ALAN, CONTOSO, GRACE, LINUS, MAYA, NORTHWIND

AGENT_ID = UUID("7a1b2c3d-0000-4000-8000-00000000000a")
NOW = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def agent(
    visibility: Visibility = Visibility.TENANT, lifecycle: Lifecycle = Lifecycle.ACTIVE
) -> Agent:
    return Agent(
        id=AGENT_ID,
        tenant_id=NORTHWIND,
        kind=AgentKind.EXTERNAL,
        name="Invoice triage",
        description="Routes supplier invoices.",
        owner_id=GRACE,
        team="Finance",
        tags=["finance"],
        capabilities=["Invoice triage"],
        provider="Example Partner",
        protocol="a2a",
        endpoint_url="https://agents.example.com/a2a",
        visibility=visibility,
        lifecycle=lifecycle,
        provenance=Provenance(ProvenanceSource.MANUAL, GRACE),
        revision=1,
        latest_version=2,
        created_at=NOW,
        updated_at=NOW,
    )


def version(number: int, status: VersionStatus = VersionStatus.PUBLISHED) -> Version:
    return Version(
        tenant_id=NORTHWIND,
        agent_id=AGENT_ID,
        version=number,
        status=status,
        digest=f"sha256:{number:064x}",
        source=ProvenanceSource.MANUAL,
        snapshot={},
        published_by=GRACE,
        published_at=NOW,
    )


def grant(user: UUID, permission: GrantPermission) -> Grant:
    return Grant(AGENT_ID, user, permission, GRACE, NOW)


VERSIONS = [version(2), version(1, VersionStatus.WITHDRAWN)]


def test_other_tenant_is_not_found_even_for_admin() -> None:
    decision = decide(agent(), [], VERSIONS, Actor(CONTOSO, MAYA, "admin"), AccessAction.VIEW)
    assert decision.reason is Reason.NOT_FOUND
    assert decision.hidden


def test_missing_agent_is_not_found() -> None:
    decision = decide(None, [], [], Actor(NORTHWIND, ADA, "admin"), AccessAction.LAUNCH)
    assert decision.reason is Reason.NOT_FOUND


@pytest.mark.parametrize(
    ("visibility", "grants", "user", "role", "expected"),
    [
        (Visibility.PRIVATE, [], ALAN, "viewer", Reason.NOT_VISIBLE),
        (Visibility.PRIVATE, [], GRACE, "builder", Reason.ALLOWED),
        (Visibility.PRIVATE, [], ADA, "admin", Reason.ALLOWED),
        (
            Visibility.PRIVATE,
            [grant(ALAN, GrantPermission.USE)],
            ALAN,
            "viewer",
            Reason.NOT_VISIBLE,
        ),
        (
            Visibility.PRIVATE,
            [grant(LINUS, GrantPermission.MANAGE)],
            LINUS,
            "builder",
            Reason.ALLOWED,
        ),
        (Visibility.RESTRICTED, [], ALAN, "viewer", Reason.NOT_VISIBLE),
        (Visibility.RESTRICTED, [grant(ALAN, GrantPermission.USE)], ALAN, "viewer", Reason.ALLOWED),
        (Visibility.TENANT, [], ALAN, "viewer", Reason.ALLOWED),
    ],
)
def test_view_follows_visibility_and_grants(
    visibility: Visibility, grants: list[Grant], user: UUID, role: str, expected: Reason
) -> None:
    actor = Actor(NORTHWIND, user, role)  # type: ignore[arg-type]
    assert decide(agent(visibility), grants, [], actor, AccessAction.VIEW).reason is expected


def test_launch_without_version_resolves_latest_published() -> None:
    decision = decide(agent(), [], VERSIONS, Actor(NORTHWIND, ALAN, "viewer"), AccessAction.LAUNCH)
    assert decision.reason is Reason.ALLOWED
    assert decision.version is not None and decision.version.version == 2


def test_launch_of_withdrawn_version_is_denied() -> None:
    decision = decide(
        agent(), [], VERSIONS, Actor(NORTHWIND, ADA, "admin"), AccessAction.LAUNCH, version=1
    )
    assert decision.reason is Reason.VERSION_WITHDRAWN
    assert not decision.allowed


def test_launch_with_only_withdrawn_versions_has_no_published_version() -> None:
    decision = decide(
        agent(),
        [],
        [version(1, VersionStatus.WITHDRAWN)],
        Actor(NORTHWIND, GRACE, "builder"),
        AccessAction.LAUNCH,
    )
    assert decision.reason is Reason.NO_PUBLISHED_VERSION


@pytest.mark.parametrize(
    ("lifecycle", "expected"),
    [
        (Lifecycle.DRAFT, Reason.AGENT_NOT_LAUNCHABLE),
        (Lifecycle.RETIRED, Reason.AGENT_RETIRED),
        (Lifecycle.DEPRECATED, Reason.ALLOWED),
    ],
)
def test_launch_depends_on_lifecycle(lifecycle: Lifecycle, expected: Reason) -> None:
    actor = Actor(NORTHWIND, GRACE, "builder")
    decision = decide(agent(lifecycle=lifecycle), [], VERSIONS, actor, AccessAction.LAUNCH)
    assert decision.reason is expected


def test_launch_of_unknown_version_is_denied() -> None:
    actor = Actor(NORTHWIND, GRACE, "builder")
    decision = decide(agent(), [], VERSIONS, actor, AccessAction.LAUNCH, version=9)
    assert decision.reason is Reason.VERSION_NOT_FOUND


@pytest.mark.parametrize(
    ("user", "role", "grants", "expected"),
    [
        (ALAN, "viewer", [], Reason.ROLE_INSUFFICIENT),
        (LINUS, "builder", [], Reason.NOT_OWNER),
        (LINUS, "builder", [grant(LINUS, GrantPermission.USE)], Reason.NOT_OWNER),
        (LINUS, "builder", [grant(LINUS, GrantPermission.MANAGE)], Reason.ALLOWED),
        (GRACE, "builder", [], Reason.ALLOWED),
        (ADA, "admin", [], Reason.ALLOWED),
    ],
)
def test_manage_requires_owner_manage_grant_or_admin(
    user: UUID, role: str, grants: list[Grant], expected: Reason
) -> None:
    actor = Actor(NORTHWIND, user, role)  # type: ignore[arg-type]
    assert decide(agent(), grants, [], actor, AccessAction.MANAGE).reason is expected


def test_publish_is_refused_for_retired_agents() -> None:
    actor = Actor(NORTHWIND, GRACE, "builder")
    decision = decide(agent(lifecycle=Lifecycle.RETIRED), [], [], actor, AccessAction.PUBLISH)
    assert decision.reason is Reason.AGENT_RETIRED


def test_effective_access_for_viewer_on_tenant_agent() -> None:
    assert effective_access(agent(), None, Actor(NORTHWIND, ALAN, "viewer")) == {
        "view": True,
        "launch": True,
        "manage": False,
        "publish": False,
    }
