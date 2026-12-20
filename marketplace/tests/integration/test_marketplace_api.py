from collections.abc import Awaitable, Callable
from typing import Any
from uuid import UUID, uuid4

import httpx
import pytest
from agentos_messaging import EventEnvelope
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, func, select
from sqlalchemy.ext.asyncio import AsyncEngine

from agentos_marketplace.adapters.registry_client import RegistryClient
from agentos_marketplace.adapters.repository import SqlUnitOfWork
from agentos_marketplace.adapters.tables import event_inbox, metadata
from agentos_marketplace.application.sync import RegistryEventHandler
from tests.conftest import ADA, ALAN, CONTOSO, FABRIKAM, GRACE, LINUS, MAYA, NORTHWIND, OMAR, PAT
from tests.fakes import FakeRegistry, approval_event
from tests.integration.conftest import FakeGovernance, eventually

pytestmark = pytest.mark.integration
API = "/api/v1/marketplace"
UserHeaders = Callable[[UUID, UUID, str], dict[str, str]]
Start = Callable[[], Awaitable[None]]
Publish = Callable[[EventEnvelope], Awaitable[None]]


def names(body: dict[str, Any]) -> list[str]:
    return [item["name"] if "name" in item else item["agent"]["name"] for item in body["items"]]


async def listable(client: httpx.AsyncClient, headers: dict[str, str]) -> dict[str, Any]:
    response = await client.get(f"{API}/agents", headers=headers)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def search(
    client: httpx.AsyncClient, headers: dict[str, str], **params: Any
) -> dict[str, Any]:
    response = await client.get(f"{API}/listings", params=params, headers=headers)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


async def list_agent(
    client: httpx.AsyncClient,
    headers: dict[str, str],
    agent_id: str,
    category: str = "finance",
    version: int | None = None,
) -> dict[str, Any]:
    response = await client.post(
        f"{API}/listings",
        json={"agent_id": agent_id, "category": category, "version": version},
        headers=headers,
    )
    assert response.status_code == 201, response.text
    body: dict[str, Any] = response.json()
    return body


async def test_marketplace_started_after_registry_shows_existing_agents(
    marketplace: httpx.AsyncClient,
    fake_registry: FakeRegistry,
    start_worker: Start,
    as_user: UserHeaders,
) -> None:
    supplier = fake_registry.register(
        NORTHWIND, GRACE, "Supplier Lookup", team="Finance", capabilities=["Supplier lookup"]
    )
    fake_registry.publish(supplier["id"])
    private = fake_registry.register(NORTHWIND, GRACE, "Payroll Helper", visibility="private")
    fake_registry.publish(private["id"])
    contoso = fake_registry.register(CONTOSO, OMAR, "Contoso Helper")
    fake_registry.publish(contoso["id"])
    alan = as_user(ALAN, NORTHWIND, "viewer")
    assert await listable(marketplace, alan) == {"items": [], "next_cursor": None}

    await start_worker()
    body = await eventually(lambda: listable(marketplace, alan), lambda b: len(b["items"]) == 1)
    assert names(body) == ["Supplier Lookup"]
    assert body["items"][0]["latest_version"] == 1
    assert body["items"][0]["listing"] is None
    grace = as_user(GRACE, NORTHWIND, "builder")
    assert names(await listable(marketplace, grace)) == ["Payroll Helper", "Supplier Lookup"]
    assert names(await listable(marketplace, as_user(MAYA, CONTOSO, "admin"))) == ["Contoso Helper"]

    listed = await list_agent(marketplace, grace, supplier["id"])
    assert listed["status"] == "published" and listed["available"] is True
    assert listed["offered_version"]["version"] == 1
    found = await search(marketplace, alan)
    assert names(found) == ["Supplier Lookup"]
    assert found["items"][0]["id"] == listed["id"]
    assert await search(marketplace, as_user(MAYA, CONTOSO, "admin")) == {
        "items": [],
        "next_cursor": None,
    }


async def test_community_feed_engagement_and_visibility(
    marketplace: httpx.AsyncClient,
    fake_registry: FakeRegistry,
    start_worker: Start,
    as_user: UserHeaders,
) -> None:
    agent = fake_registry.register(NORTHWIND, GRACE, "Community Helper", team="Finance")
    fake_registry.publish(agent["id"])
    private = fake_registry.register(NORTHWIND, GRACE, "Private Helper", visibility="private")
    fake_registry.publish(private["id"])
    grace = as_user(GRACE, NORTHWIND, "builder")
    alan = as_user(ALAN, NORTHWIND, "viewer")
    maya = as_user(MAYA, CONTOSO, "admin")
    unlicensed = as_user(PAT, FABRIKAM, "admin")
    await start_worker()
    await eventually(lambda: listable(marketplace, grace), lambda b: len(b["items"]) == 2)
    listing = await list_agent(marketplace, grace, agent["id"])
    hidden = await list_agent(marketplace, grace, private["id"])
    path = f"{API}/listings/{listing['id']}"

    feed = await marketplace.get(f"{API}/feed", headers=grace, params={"limit": 1})
    assert feed.status_code == 200
    assert names(feed.json()) == ["Private Helper"]
    cursor = feed.json()["next_cursor"]
    assert cursor
    page = await marketplace.get(f"{API}/feed", headers=grace, params={"cursor": cursor})
    assert names(page.json()) == ["Community Helper"]
    assert (
        await marketplace.get(f"{API}/feed", headers=alan, params={"cursor": cursor})
    ).status_code == 400
    assert (await marketplace.get(f"{API}/feed", headers=unlicensed)).status_code == 403
    assert (await marketplace.get(f"{API}/feed", headers=maya)).json()["items"] == []
    assert (
        await marketplace.get(f"{API}/listings/{hidden['id']}/comments", headers=alan)
    ).status_code == 404
    assert (await marketplace.get(f"{path}/comments", headers=maya)).status_code == 404
    assert (
        await marketplace.put(f"{path}/like", headers=maya, json={"liked": True})
    ).status_code == 404

    liked = {"like_count": 1, "comment_count": 0, "adopter_count": 0, "liked": True}
    for _ in range(2):
        response = await marketplace.put(f"{path}/like", headers=alan, json={"liked": True})
        assert response.status_code == 200, response.text
        assert response.json() == liked
    for invalid in ("  ", "text\x00"):
        assert (
            await marketplace.post(f"{path}/comments", headers=alan, json={"body": invalid})
        ).status_code == 422
    for comment in ("Works for reconciliation.", "I shared it with the team."):
        response = await marketplace.post(
            f"{path}/comments", headers=alan, json={"body": f" {comment} "}
        )
        assert response.status_code == 201, response.text
        assert (response.json()["author_id"], response.json()["body"]) == (str(ALAN), comment)
    thread = await marketplace.get(f"{path}/comments", headers=grace, params={"limit": 1})
    assert [c["body"] for c in thread.json()["items"]] == ["I shared it with the team."]
    older = await marketplace.get(
        f"{path}/comments", headers=grace, params={"cursor": thread.json()["next_cursor"]}
    )
    assert [c["body"] for c in older.json()["items"]] == ["Works for reconciliation."]

    for _ in range(2):
        assert (await marketplace.post(f"{path}/launch", headers=alan)).status_code == 200
    viewer_feed = await marketplace.get(f"{API}/feed", headers=alan, params={"team": "finance"})
    post = viewer_feed.json()["items"][0]
    assert post["published_by"] == str(GRACE)
    assert post["agent"]["team"] == "Finance"
    assert post["engagement"] == {
        "like_count": 1,
        "comment_count": 2,
        "adopter_count": 1,
        "liked": True,
    }
    publisher_feed = await marketplace.get(f"{API}/feed", headers=grace, params={"q": "Community"})
    assert publisher_feed.json()["items"][0]["engagement"]["liked"] is False
    unliked = await marketplace.put(f"{path}/like", headers=alan, json={"liked": False})
    assert unliked.json() == {
        "like_count": 0,
        "comment_count": 2,
        "adopter_count": 1,
        "liked": False,
    }

    assert (await marketplace.post(f"{path}/withdraw", headers=grace)).status_code == 200
    assert (await marketplace.get(f"{path}/comments", headers=alan)).status_code == 404
    assert (
        await marketplace.post(f"{path}/comments", headers=alan, json={"body": "Hi"})
    ).status_code == 404


async def test_registry_events_update_the_projection_idempotently(
    marketplace: httpx.AsyncClient,
    fake_registry: FakeRegistry,
    start_worker: Start,
    publish_event: Publish,
    engine: AsyncEngine,
    registry_client: RegistryClient,
    as_user: UserHeaders,
) -> None:
    await start_worker()
    alan = as_user(ALAN, NORTHWIND, "viewer")
    grace = as_user(GRACE, NORTHWIND, "builder")
    agent = fake_registry.register(NORTHWIND, GRACE, "Invoice Triage", kind="native")
    await publish_event(fake_registry.event("agent.registered.v1", agent["id"]))
    body = await eventually(lambda: listable(marketplace, alan), lambda b: len(b["items"]) == 1)
    assert body["items"][0]["latest_version"] is None

    fake_registry.publish(agent["id"])
    await publish_event(fake_registry.event("agent.version.published.v1", agent["id"], version=1))
    await eventually(
        lambda: listable(marketplace, alan), lambda b: b["items"][0]["latest_version"] == 1
    )
    listing = await list_agent(marketplace, grace, agent["id"], category="operations")
    assert names(await search(marketplace, alan)) == ["Invoice Triage"]

    fake_registry.withdraw(agent["id"], 1)
    withdrawn = fake_registry.event("agent.version.withdrawn.v1", agent["id"], version=1)
    await publish_event(withdrawn)
    await eventually(lambda: search(marketplace, alan), lambda b: b["items"] == [])
    hidden = await marketplace.get(f"{API}/listings/{listing['id']}", headers=alan)
    assert hidden.status_code == 404
    managed = await marketplace.get(f"{API}/listings/{listing['id']}", headers=grace)
    assert managed.status_code == 200
    assert (managed.json()["available"], managed.json()["offered_version"]) == (False, None)
    assert managed.json()["can_manage"] is True

    handler = RegistryEventHandler(registry_client, SqlUnitOfWork(engine))
    await handler(withdrawn)
    await handler(withdrawn)
    async with engine.connect() as conn:
        claimed = await conn.scalar(
            select(func.count())
            .select_from(event_inbox)
            .where(event_inbox.c.event_id == withdrawn.id)
        )
        total = await conn.scalar(select(func.count()).select_from(event_inbox))
    assert claimed == 1
    assert total == 3


async def test_withdrawn_version_launch_is_denied_even_with_a_stale_listing(
    marketplace: httpx.AsyncClient,
    fake_registry: FakeRegistry,
    start_worker: Start,
    as_user: UserHeaders,
) -> None:
    latest = fake_registry.register(NORTHWIND, GRACE, "Latest Agent")
    fake_registry.publish(latest["id"])
    second = fake_registry.publish(latest["id"])
    pinned = fake_registry.register(NORTHWIND, GRACE, "Pinned Agent")
    first = fake_registry.publish(pinned["id"])
    await start_worker()
    alan = as_user(ALAN, NORTHWIND, "viewer")
    grace = as_user(GRACE, NORTHWIND, "builder")
    await eventually(lambda: listable(marketplace, alan), lambda b: len(b["items"]) == 2)
    latest_listing = await list_agent(marketplace, grace, latest["id"])
    pinned_listing = await list_agent(marketplace, grace, pinned["id"], version=1)

    launched = await marketplace.post(f"{API}/listings/{latest_listing['id']}/launch", headers=alan)
    assert launched.status_code == 200
    assert (launched.json()["version"], launched.json()["digest"]) == (2, second["digest"])

    # Withdrawn in the registry; the marketplace has not received any event (stale projection).
    fake_registry.withdraw(latest["id"], 2)
    fake_registry.withdraw(pinned["id"], 1)
    assert names(await search(marketplace, alan)) == ["Latest Agent", "Pinned Agent"]

    explicit = await marketplace.post(
        f"{API}/listings/{latest_listing['id']}/launch", json={"version": 2}, headers=alan
    )
    assert explicit.status_code == 409
    assert explicit.json()["error"]["details"] == [
        {"field": "version", "issue": "version_withdrawn"}
    ]
    fallback = await marketplace.post(f"{API}/listings/{latest_listing['id']}/launch", headers=alan)
    assert fallback.status_code == 200 and fallback.json()["version"] == 1

    denied = await marketplace.post(f"{API}/listings/{pinned_listing['id']}/launch", headers=alan)
    assert denied.status_code == 409
    assert denied.json()["error"]["code"] == "conflict"
    assert denied.json()["error"]["details"] == [{"field": "version", "issue": "version_withdrawn"}]
    assert first["status"] == "withdrawn"
    # The denial refreshed the projection, so discovery no longer offers the pinned listing.
    assert names(await search(marketplace, alan)) == ["Latest Agent"]
    gone = await marketplace.get(f"{API}/listings/{pinned_listing['id']}/versions/1", headers=alan)
    assert gone.status_code == 404


async def test_visibility_change_in_registry_blocks_launch_of_a_stale_listing(
    marketplace: httpx.AsyncClient,
    fake_registry: FakeRegistry,
    start_worker: Start,
    as_user: UserHeaders,
) -> None:
    agent = fake_registry.register(NORTHWIND, GRACE, "Restricted Soon")
    fake_registry.publish(agent["id"])
    await start_worker()
    alan = as_user(ALAN, NORTHWIND, "viewer")
    await eventually(lambda: listable(marketplace, alan), lambda b: len(b["items"]) == 1)
    listing = await list_agent(marketplace, as_user(GRACE, NORTHWIND, "builder"), agent["id"])
    fake_registry.update(agent["id"], visibility="restricted")

    denied = await marketplace.post(f"{API}/listings/{listing['id']}/launch", headers=alan)
    assert denied.status_code == 404
    assert denied.json()["error"]["code"] == "not_found"
    assert await search(marketplace, alan) == {"items": [], "next_cursor": None}


async def test_another_tenant_cannot_see_or_use_listings_by_id(
    marketplace: httpx.AsyncClient,
    fake_registry: FakeRegistry,
    start_worker: Start,
    as_user: UserHeaders,
) -> None:
    agent = fake_registry.register(NORTHWIND, GRACE, "Northwind Only")
    fake_registry.publish(agent["id"])
    await start_worker()
    grace = as_user(GRACE, NORTHWIND, "builder")
    await eventually(lambda: listable(marketplace, grace), lambda b: len(b["items"]) == 1)
    listing = await list_agent(marketplace, grace, agent["id"])
    maya = as_user(MAYA, CONTOSO, "admin")
    linus_contoso = as_user(LINUS, CONTOSO, "viewer")
    checks = [
        await marketplace.get(f"{API}/listings/{listing['id']}", headers=maya),
        await marketplace.get(f"{API}/listings/{listing['id']}/versions/1", headers=maya),
        await marketplace.post(f"{API}/listings/{listing['id']}/launch", headers=maya),
        await marketplace.post(f"{API}/listings/{listing['id']}/withdraw", headers=maya),
        await marketplace.post(
            f"{API}/listings", json={"agent_id": agent["id"], "category": "finance"}, headers=maya
        ),
        await marketplace.post(f"{API}/listings/{listing['id']}/launch", headers=linus_contoso),
    ]
    assert [response.status_code for response in checks] == [404] * 6
    assert {response.json()["error"]["code"] for response in checks} == {"not_found"}
    assert await search(marketplace, maya) == {"items": [], "next_cursor": None}
    assert await listable(marketplace, maya) == {"items": [], "next_cursor": None}
    still = await marketplace.get(f"{API}/listings/{listing['id']}", headers=grace)
    assert still.json()["status"] == "published"


async def test_search_filters_and_pagination(
    marketplace: httpx.AsyncClient,
    fake_registry: FakeRegistry,
    start_worker: Start,
    as_user: UserHeaders,
) -> None:
    specs = [
        ("Contract Reviewer", "Legal", "Partner Co", ["Clause review"], "legal", "partner"),
        ("Invoice Triage", "Finance", None, ["Invoice routing"], "finance", "native"),
        (
            "Supplier Lookup",
            "Finance",
            "Example Partner",
            ["Supplier search"],
            "finance",
            "external",
        ),
        ("Ticket Summarizer", "Support", "Example Partner", ["Summaries"], "support", "external"),
    ]
    ids = {}
    for name, team, provider, capabilities, _, kind in specs:
        agent = fake_registry.register(
            NORTHWIND,
            GRACE,
            name,
            team=team,
            provider=provider,
            capabilities=capabilities,
            kind=kind,
        )
        fake_registry.publish(agent["id"])
        ids[name] = agent["id"]
    await start_worker()
    grace = as_user(GRACE, NORTHWIND, "builder")
    await eventually(lambda: listable(marketplace, grace), lambda b: len(b["items"]) == 4)
    for name, *_, category, _ in specs:
        await list_agent(marketplace, grace, ids[name], category=category)
    alan = as_user(ALAN, NORTHWIND, "viewer")
    assert names(await search(marketplace, alan, q="invoice")) == ["Invoice Triage"]
    assert names(await search(marketplace, alan, q="clause review")) == ["Contract Reviewer"]
    assert names(await search(marketplace, alan, team="finance")) == [
        "Invoice Triage",
        "Supplier Lookup",
    ]
    assert names(await search(marketplace, alan, category="support")) == ["Ticket Summarizer"]
    assert names(await search(marketplace, alan, provider="example partner")) == [
        "Supplier Lookup",
        "Ticket Summarizer",
    ]
    assert names(await search(marketplace, alan, kind="partner")) == ["Contract Reviewer"]
    assert names(await search(marketplace, alan, q="100%")) == []

    first = await search(marketplace, alan, limit=3)
    assert names(first) == ["Contract Reviewer", "Invoice Triage", "Supplier Lookup"]
    second = await search(marketplace, alan, limit=3, cursor=first["next_cursor"])
    assert (names(second), second["next_cursor"]) == (["Ticket Summarizer"], None)
    foreign = await marketplace.get(
        f"{API}/listings", params={"cursor": first["next_cursor"]}, headers=grace
    )
    assert foreign.status_code == 400
    bad = await marketplace.get(f"{API}/listings", params={"category": "games"}, headers=alan)
    assert bad.status_code == 422


async def test_assistants_cannot_be_listed_even_with_an_existing_version(
    marketplace: httpx.AsyncClient,
    fake_registry: FakeRegistry,
    as_user: UserHeaders,
) -> None:
    assistant = fake_registry.register(NORTHWIND, GRACE, "Claude Code", kind="assistant")
    fake_registry.publish(assistant["id"])
    grace = as_user(GRACE, NORTHWIND, "builder")
    response = await marketplace.post(
        f"{API}/listings",
        json={"agent_id": assistant["id"], "category": "operations"},
        headers=grace,
    )
    assert response.status_code == 409
    assert response.json()["error"]["message"] == "AI assistants cannot be listed in Marketplace."
    assert (await listable(marketplace, grace))["items"] == []


async def test_publish_withdraw_and_version_rules(
    marketplace: httpx.AsyncClient,
    fake_registry: FakeRegistry,
    start_worker: Start,
    as_user: UserHeaders,
) -> None:
    agent = fake_registry.register(NORTHWIND, GRACE, "Policy Helper", kind="native")
    fake_registry.publish(agent["id"])
    fake_registry.publish(agent["id"])
    fake_registry.withdraw(agent["id"], 1)
    draft = fake_registry.register(NORTHWIND, GRACE, "Draft Agent", lifecycle="draft")
    retired = fake_registry.register(NORTHWIND, GRACE, "Old Agent")
    fake_registry.publish(retired["id"])
    fake_registry.update(retired["id"], lifecycle="retired")
    await start_worker()
    grace = as_user(GRACE, NORTHWIND, "builder")
    alan = as_user(ALAN, NORTHWIND, "viewer")
    linus = as_user(LINUS, NORTHWIND, "builder")
    await eventually(lambda: listable(marketplace, grace), lambda b: len(b["items"]) == 3)

    def body(agent_id: str, version: int | None = None) -> dict[str, Any]:
        return {"agent_id": agent_id, "category": "operations", "version": version}

    viewer = await marketplace.post(f"{API}/listings", json=body(agent["id"]), headers=alan)
    assert viewer.status_code == 403 and viewer.json()["error"]["code"] == "forbidden"
    not_owner = await marketplace.post(f"{API}/listings", json=body(agent["id"]), headers=linus)
    assert not_owner.status_code == 403
    withdrawn_pin = await marketplace.post(
        f"{API}/listings", json=body(agent["id"], 1), headers=grace
    )
    assert withdrawn_pin.status_code == 409
    no_version = await marketplace.post(f"{API}/listings", json=body(draft["id"]), headers=grace)
    assert no_version.status_code == 409
    old = await marketplace.post(f"{API}/listings", json=body(retired["id"]), headers=grace)
    assert old.status_code == 409
    unknown = await marketplace.post(f"{API}/listings", json=body(str(uuid4())), headers=grace)
    assert unknown.status_code == 404
    extra = await marketplace.post(
        f"{API}/listings", json={**body(agent["id"]), "featured": True}, headers=grace
    )
    assert extra.status_code == 422

    created = await marketplace.post(f"{API}/listings", json=body(agent["id"], 2), headers=grace)
    assert created.status_code == 201
    listing = created.json()
    assert created.headers["location"] == f"{API}/listings/{listing['id']}"
    assert [v["version"] for v in listing["versions"]] == [2]
    assert listing["pinned_version"] == 2
    assert listing["version"] == 2
    version = await marketplace.get(f"{API}/listings/{listing['id']}/versions/2", headers=alan)
    assert version.status_code == 200
    assert version.json()["model"] == {"provider": "local", "name": "echo"}
    assert "instructions" not in version.text
    other = await marketplace.get(f"{API}/listings/{listing['id']}/versions/1", headers=alan)
    assert other.status_code == 404
    wrong = await marketplace.post(
        f"{API}/listings/{listing['id']}/launch", json={"version": 1}, headers=alan
    )
    assert wrong.status_code == 409
    handoff = await marketplace.post(f"{API}/listings/{listing['id']}/launch", headers=alan)
    assert handoff.status_code == 200
    assert handoff.json()["target"] == {
        "mode": "hosted",
        "module": "runtime",
        "endpoint_url": None,
        "protocol": None,
    }
    assert handoff.json()["kind"] == "native" and handoff.json()["version"] == 2

    by_viewer = await marketplace.post(f"{API}/listings/{listing['id']}/withdraw", headers=alan)
    assert by_viewer.status_code == 403
    withdrawn = await marketplace.post(f"{API}/listings/{listing['id']}/withdraw", headers=grace)
    assert withdrawn.status_code == 200 and withdrawn.json()["status"] == "withdrawn"
    assert withdrawn.json()["withdrawn_at"] is not None
    assert withdrawn.json()["withdrawal_reason"] == "manual"
    again = await marketplace.post(f"{API}/listings/{listing['id']}/withdraw", headers=grace)
    assert again.status_code == 200 and again.json()["status"] == "withdrawn"
    assert names(await search(marketplace, alan)) == []
    gone = await marketplace.post(f"{API}/listings/{listing['id']}/launch", headers=alan)
    assert gone.status_code == 404
    admin_view = await marketplace.get(
        f"{API}/listings/{listing['id']}", headers=as_user(ADA, NORTHWIND, "admin")
    )
    assert admin_view.status_code == 200 and admin_view.json()["available"] is False

    republished = await marketplace.post(f"{API}/listings", json=body(agent["id"]), headers=grace)
    assert republished.status_code == 200
    assert republished.json()["id"] == listing["id"]
    assert republished.json()["pinned_version"] is None
    assert republished.json()["withdrawal_reason"] is None
    assert names(await search(marketplace, alan)) == ["Policy Helper"]
    agents = await listable(marketplace, alan)
    assert [item["listing"] for item in agents["items"] if item["name"] == "Policy Helper"] == [
        {"id": listing["id"], "status": "published", "category": "operations"}
    ]


async def test_listing_needs_governance_approval_only_where_core_requires_it(
    marketplace: httpx.AsyncClient,
    fake_registry: FakeRegistry,
    fake_governance: FakeGovernance,
    start_worker: Start,
    as_user: UserHeaders,
) -> None:
    northwind = fake_registry.register(NORTHWIND, GRACE, "Approved Agent")
    fake_registry.publish(northwind["id"])
    latest = fake_registry.publish(northwind["id"])
    contoso = fake_registry.register(CONTOSO, OMAR, "Ordinary Agent")
    fake_registry.publish(contoso["id"])
    await start_worker()
    grace = as_user(GRACE, NORTHWIND, "builder")
    omar = as_user(OMAR, CONTOSO, "builder")
    await eventually(lambda: listable(marketplace, grace), lambda b: len(b["items"]) == 1)
    await eventually(lambda: listable(marketplace, omar), lambda b: len(b["items"]) == 1)
    fake_governance.required = {str(NORTHWIND): ["agent.list"], str(CONTOSO): ["agent.execute"]}
    body = {"agent_id": northwind["id"], "category": "finance"}

    fake_governance.decision = {"allowed": False, "reason": "approval_pending"}
    pending = await marketplace.post(f"{API}/listings", json=body, headers=grace)
    assert pending.status_code == 403
    assert pending.json()["error"]["details"] == [
        {"field": "approval", "issue": "approval_pending"}
    ]
    assert fake_governance.queries == [
        {
            "tenant_id": str(NORTHWIND),
            "agent_id": northwind["id"],
            "agent_version": 2,
            "action": "agent.list",
            "scope": "general",
            "digest": latest["digest"],
            "approval_id": None,
        }
    ]

    fake_governance.down = True
    unreachable = await marketplace.post(f"{API}/listings", json=body, headers=grace)
    assert unreachable.status_code == 503
    assert unreachable.json()["error"]["details"] == [
        {"field": "approval", "issue": "governance_unavailable"}
    ]
    ordinary = await list_agent(marketplace, omar, contoso["id"])
    assert ordinary["pinned_version"] is None
    assert len(fake_governance.queries) == 1

    fake_governance.down = False
    fake_governance.decision = {"allowed": True, "reason": "approved"}
    approved = await marketplace.post(f"{API}/listings", json=body, headers=grace)
    assert approved.status_code == 201
    assert (approved.json()["pinned_version"], approved.json()["version"]) == (2, 2)

    fake_governance.core_down = True
    core = await marketplace.post(f"{API}/listings", json={**body, "version": 1}, headers=grace)
    assert core.status_code == 503
    assert core.json()["error"]["details"] == [{"field": "approval", "issue": "core_unavailable"}]


async def test_launch_rechecks_the_listing_approval_where_core_requires_it(
    marketplace: httpx.AsyncClient,
    fake_registry: FakeRegistry,
    fake_governance: FakeGovernance,
    start_worker: Start,
    as_user: UserHeaders,
) -> None:
    gated = fake_registry.register(NORTHWIND, GRACE, "Gated Agent")
    published = fake_registry.publish(gated["id"])
    open_agent = fake_registry.register(CONTOSO, OMAR, "Open Agent")
    fake_registry.publish(open_agent["id"])
    await start_worker()
    grace = as_user(GRACE, NORTHWIND, "builder")
    alan = as_user(ALAN, NORTHWIND, "viewer")
    omar = as_user(OMAR, CONTOSO, "builder")
    await eventually(lambda: listable(marketplace, grace), lambda b: len(b["items"]) == 1)
    await eventually(lambda: listable(marketplace, omar), lambda b: len(b["items"]) == 1)
    fake_governance.required = {str(NORTHWIND): ["agent.list"]}
    listing = await list_agent(marketplace, grace, gated["id"])
    open_listing = await list_agent(marketplace, omar, open_agent["id"])
    launch = f"{API}/listings/{listing['id']}/launch"
    query = {
        "tenant_id": str(NORTHWIND),
        "agent_id": gated["id"],
        "agent_version": 1,
        "action": "agent.list",
        "scope": "general",
        "digest": published["digest"],
        "approval_id": None,
    }

    allowed = await marketplace.post(launch, headers=alan)
    assert allowed.status_code == 200, allowed.text
    assert (allowed.json()["version"], allowed.json()["digest"]) == (1, published["digest"])
    assert fake_governance.queries == [query, query]

    fake_governance.decision = {"allowed": False, "reason": "approval_revoked"}
    revoked = await marketplace.post(launch, headers=alan)
    assert revoked.status_code == 403
    assert revoked.json()["error"]["details"] == [
        {"field": "approval", "issue": "approval_revoked"}
    ]

    fake_governance.down = True
    unreachable = await marketplace.post(launch, headers=alan)
    assert unreachable.status_code == 503
    assert unreachable.json()["error"]["details"] == [
        {"field": "approval", "issue": "governance_unavailable"}
    ]
    ordinary = await marketplace.post(f"{API}/listings/{open_listing['id']}/launch", headers=omar)
    assert ordinary.status_code == 200
    assert len(fake_governance.queries) == 3


async def test_revoked_listing_approval_withdraws_only_the_listing_it_covered(
    marketplace: httpx.AsyncClient,
    engine: AsyncEngine,
    fake_registry: FakeRegistry,
    fake_governance: FakeGovernance,
    start_worker: Start,
    publish_approval: Publish,
    as_user: UserHeaders,
) -> None:
    agent = fake_registry.register(NORTHWIND, GRACE, "Revocable Agent")
    first = fake_registry.publish(agent["id"])
    second = fake_registry.publish(agent["id"])
    other = fake_registry.register(NORTHWIND, GRACE, "Untouched Agent")
    fake_registry.publish(other["id"])
    await start_worker()
    grace = as_user(GRACE, NORTHWIND, "builder")
    alan = as_user(ALAN, NORTHWIND, "viewer")
    await eventually(lambda: listable(marketplace, grace), lambda b: len(b["items"]) == 2)
    fake_governance.required = {str(NORTHWIND): ["agent.list"]}
    listing = await list_agent(marketplace, grace, agent["id"])
    await list_agent(marketplace, grace, other["id"])
    assert listing["pinned_version"] == 2

    def revocation(**overrides: Any) -> EventEnvelope:
        fields: dict[str, Any] = {"digest": second["digest"], **overrides}
        return approval_event(NORTHWIND, agent["id"], 2, **fields)

    for unrelated in (
        revocation(action="agent.execute"),
        revocation(action=None),
        revocation(decision="approved"),
        revocation(scope="mcp"),
        revocation(digest=first["digest"]),
        approval_event(NORTHWIND, agent["id"], 1, digest=first["digest"]),
        approval_event(CONTOSO, agent["id"], 2, digest=second["digest"]),
    ):
        await publish_approval(unrelated)
    await publish_approval(revocation())

    async def detail() -> dict[str, Any]:
        response = await marketplace.get(f"{API}/listings/{listing['id']}", headers=grace)
        assert response.status_code == 200, response.text
        body: dict[str, Any] = response.json()
        return body

    withdrawn = await eventually(detail, lambda b: b["status"] == "withdrawn")
    assert (withdrawn["withdrawal_reason"], withdrawn["available"]) == ("approval_revoked", False)
    assert names(await search(marketplace, alan)) == ["Untouched Agent"]
    async with engine.connect() as conn:
        claimed = (await conn.execute(select(func.count()).select_from(event_inbox))).scalar_one()
    assert claimed == 8
    launch = await marketplace.post(f"{API}/listings/{listing['id']}/launch", headers=alan)
    assert launch.status_code == 404

    fake_governance.decision = {"allowed": False, "reason": "approval_revoked"}
    relist = await marketplace.post(
        f"{API}/listings", json={"agent_id": agent["id"], "category": "finance"}, headers=grace
    )
    assert relist.status_code == 403
    manual = await marketplace.post(f"{API}/listings/{listing['id']}/withdraw", headers=grace)
    assert manual.json()["withdrawal_reason"] == "approval_revoked"


async def test_registry_outage_fails_closed_for_decisions_only(
    marketplace: httpx.AsyncClient,
    fake_registry: FakeRegistry,
    start_worker: Start,
    as_user: UserHeaders,
) -> None:
    agent = fake_registry.register(NORTHWIND, GRACE, "Resilient Agent")
    fake_registry.publish(agent["id"])
    await start_worker()
    grace = as_user(GRACE, NORTHWIND, "builder")
    alan = as_user(ALAN, NORTHWIND, "viewer")
    await eventually(lambda: listable(marketplace, alan), lambda b: len(b["items"]) == 1)
    listing = await list_agent(marketplace, grace, agent["id"])
    fake_registry.down = True
    assert names(await search(marketplace, alan)) == ["Resilient Agent"]
    launch = await marketplace.post(f"{API}/listings/{listing['id']}/launch", headers=alan)
    assert launch.status_code == 503
    assert launch.json()["error"]["code"] == "dependency_unavailable"
    withdraw = await marketplace.post(f"{API}/listings/{listing['id']}/withdraw", headers=grace)
    assert withdraw.status_code == 503
    ready = await marketplace.get("/health/ready")
    assert ready.status_code == 503
    assert (await marketplace.get("/health/live")).json() == {"status": "ok"}


async def test_requests_need_a_marketplace_licence_and_a_session(
    marketplace: httpx.AsyncClient, as_user: UserHeaders
) -> None:
    unlicensed = await marketplace.get(f"{API}/listings", headers=as_user(PAT, FABRIKAM, "admin"))
    assert unlicensed.status_code == 403
    assert unlicensed.json()["error"]["code"] == "module_not_licensed"
    anonymous = await marketplace.get(f"{API}/listings")
    assert anonymous.status_code == 401


async def test_health_ready_checks_database_and_registry(marketplace: httpx.AsyncClient) -> None:
    ready = await marketplace.get("/health/ready")
    assert ready.json() == {"status": "ready", "checks": {"database": "ok", "registry": "ok"}}


def test_migrations_match_table_definitions(database_url: str) -> None:
    engine = create_engine(database_url)
    with engine.connect() as conn:
        context = MigrationContext.configure(conn, opts={"compare_type": True})
        assert compare_metadata(context, metadata) == []
    engine.dispose()
