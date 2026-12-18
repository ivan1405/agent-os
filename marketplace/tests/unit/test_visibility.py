from datetime import UTC, datetime
from uuid import uuid4

from agentos_marketplace.domain.model import (
    Actor,
    AgentProjection,
    Category,
    Listing,
    ListingStatus,
)
from agentos_marketplace.domain.visibility import (
    can_inspect,
    can_view,
    discoverable,
    may_manage,
    offered_version,
)
from tests.conftest import ADA, ALAN, CONTOSO, GRACE, LINUS, MAYA, NORTHWIND

NOW = datetime(2026, 12, 1, tzinfo=UTC)


def agent(**overrides: object) -> AgentProjection:
    values: dict[str, object] = {
        "tenant_id": NORTHWIND,
        "agent_id": uuid4(),
        "kind": "external",
        "name": "Supplier Lookup",
        "description": "Synthetic.",
        "owner_id": GRACE,
        "team": "Finance",
        "tags": [],
        "capabilities": ["Supplier lookup"],
        "provider": "Example Partner",
        "protocol": "a2a",
        "endpoint_url": "https://agents.example.com/a2a",
        "visibility": "tenant",
        "lifecycle": "active",
        "untrusted_fields": [],
        "revision": 3,
        "latest_version": 2,
        "grants": [],
        "versions": [
            {"version": 2, "status": "published", "digest": "sha256:" + "b" * 64},
            {"version": 1, "status": "withdrawn", "digest": "sha256:" + "a" * 64},
        ],
    }
    values.update(overrides)
    return AgentProjection(**values)  # type: ignore[arg-type]


def listing(projection: AgentProjection, **overrides: object) -> Listing:
    values: dict[str, object] = {
        "id": uuid4(),
        "tenant_id": projection.tenant_id,
        "agent_id": projection.agent_id,
        "status": ListingStatus.PUBLISHED,
        "category": Category.FINANCE,
        "version": None,
        "published_by": GRACE,
        "published_at": NOW,
        "updated_at": NOW,
    }
    values.update(overrides)
    return Listing(**values)  # type: ignore[arg-type]


VIEWER = Actor(NORTHWIND, ALAN, "viewer")
OWNER = Actor(NORTHWIND, GRACE, "builder")
BUILDER = Actor(NORTHWIND, LINUS, "builder")
ADMIN = Actor(NORTHWIND, ADA, "admin")
FOREIGN_ADMIN = Actor(CONTOSO, MAYA, "admin")


def test_visibility_follows_registry_rules() -> None:
    private = agent(visibility="private")
    restricted = agent(
        visibility="restricted", grants=[{"user_id": str(ALAN), "permission": "use"}]
    )
    managed = agent(visibility="private", grants=[{"user_id": str(LINUS), "permission": "manage"}])
    assert [can_view(private, a) for a in (VIEWER, OWNER, BUILDER, ADMIN)] == [
        False,
        True,
        False,
        True,
    ]
    assert [can_view(restricted, a) for a in (VIEWER, BUILDER)] == [True, False]
    assert can_view(managed, BUILDER) is True
    assert can_view(agent(), FOREIGN_ADMIN) is False


def test_manage_needs_builder_role_and_ownership() -> None:
    managed = agent(grants=[{"user_id": str(ALAN), "permission": "manage"}])
    assert may_manage(managed, VIEWER) is False
    assert may_manage(managed, OWNER) is True
    assert may_manage(managed, BUILDER) is False
    assert may_manage(managed, ADMIN) is True
    assert may_manage(managed, FOREIGN_ADMIN) is False


def test_offered_version_uses_pin_or_latest_and_never_a_withdrawn_one() -> None:
    projection = agent()
    assert offered_version(listing(projection), projection) == projection.versions[0]
    assert offered_version(listing(projection, version=1), projection) is None
    assert offered_version(listing(projection, version=7), projection) is None
    assert offered_version(listing(projection), agent(latest_version=None)) is None


def test_discoverable_requires_published_listing_launchable_agent_and_version() -> None:
    projection = agent()
    assert discoverable(listing(projection), projection, VIEWER) is True
    assert (
        discoverable(listing(projection, status=ListingStatus.WITHDRAWN), projection, VIEWER)
        is False
    )
    retired = agent(lifecycle="retired")
    assert discoverable(listing(retired), retired, VIEWER) is False
    deprecated = agent(lifecycle="deprecated")
    assert discoverable(listing(deprecated), deprecated, VIEWER) is True
    assert discoverable(listing(projection, version=1), projection, VIEWER) is False
    assert discoverable(listing(projection), projection, FOREIGN_ADMIN) is False


def test_managers_can_inspect_unavailable_listings() -> None:
    projection = agent()
    withdrawn = listing(projection, status=ListingStatus.WITHDRAWN)
    assert can_inspect(withdrawn, projection, OWNER) is True
    assert can_inspect(withdrawn, projection, VIEWER) is False
