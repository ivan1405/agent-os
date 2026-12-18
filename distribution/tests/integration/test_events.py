from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import uuid4

import pytest
from agentos_messaging import EventEnvelope
from agentos_messaging.testing import InMemoryBroker

from agentos_distribution.adapters.db import Store
from agentos_distribution.application.channel_service import ChannelService
from agentos_distribution.application.cursors import CursorCodec
from agentos_distribution.domain.channels import Channel, ChannelState, ChannelType, SetupStatus
from tests.integration.fakes import Siblings
from tests.integration.helpers import (
    Approvals,
    Running,
    api,
    bearer,
    issue,
    mcp_client,
    raw_initialize,
)
from tests.tokens import TokenMinter

pytestmark = pytest.mark.integration

SCHEMA = {"type": "object"}


async def test_revoked_approval_disables_live_channels_and_hides_the_version(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    agent = siblings.publish_version(tenant, SCHEMA)
    await approvals.decide(tenant, agent, 1)
    assert await approvals.projection(tenant, agent, 1) == [("mcp", "approved")]
    async with api(distribution, tokens.user(tenant)) as admin:
        body = {"type": "claude", "agent_id": str(agent), "agent_version": 1, "display_name": "c"}
        channel = (await admin.post("/channels", json=body)).json()
        bound = await issue(admin, channel_id=channel["id"])
        free = await issue(admin)

        await approvals.decide(tenant, agent, 1, "revoked")

        assert await approvals.projection(tenant, agent, 1) == [("mcp", "revoked")]
        after = (await admin.get(f"/channels/{channel['id']}")).json()
        assert (after["state"], after["state_reason"]) == ("disabled", "approval_revoked")
        system = (await admin.get("/audit", params={"action": "channel.disabled"})).json()["items"]
        assert [(a["actor_type"], a["reason"], a["channel_id"]) for a in system] == [
            ("system", "approval_revoked", channel["id"])
        ]
    assert (await raw_initialize(distribution.mcp_url, bearer(bound["token"]))).status_code == 403
    async with mcp_client(distribution.mcp_url, bearer(free["token"])) as client:
        listed = await client.call_tool("list_agents", {})
    assert listed.structured_content == {"agents": []}


async def test_older_decisions_do_not_override_newer_ones(
    distribution: Running, siblings: Siblings, approvals: Approvals
) -> None:
    tenant = uuid4()
    agent = siblings.publish_version(tenant, SCHEMA)
    now = datetime.now(UTC)
    await approvals.decide(tenant, agent, 1, "approved", occurred_at=now)
    await approvals.decide(
        tenant, agent, 1, "rejected", occurred_at=now - timedelta(minutes=5), mirror=False
    )
    await approvals.decide(tenant, agent, 1, "approved", scope="general", occurred_at=now)
    assert await approvals.projection(tenant, agent, 1) == [
        ("general", "approved"),
        ("mcp", "approved"),
    ]


class _Unused:
    async def agent_version(self, *_: Any) -> None:
        raise AssertionError("not used")

    async def probe(self, *_: Any) -> None:
        raise AssertionError("not used")


async def test_redelivered_events_are_applied_once(
    database_url: str, distribution: Running
) -> None:
    store = Store.connect(database_url)
    service = ChannelService(
        store=store,
        registry=_Unused(),
        gate=_Unused(),  # type: ignore[arg-type]
        probe=_Unused(),  # type: ignore[arg-type]
        settings=distribution.settings,
        cursors=CursorCodec("synthetic"),
    )
    tenant, agent = uuid4(), uuid4()
    now = datetime.now(UTC)
    channel = Channel(
        id=uuid4(),
        tenant_id=tenant,
        type=ChannelType.MCP,
        agent_id=agent,
        agent_version=4,
        display_name="direct",
        public_mcp_url=None,
        setup_status=SetupStatus.LOCALLY_VERIFIED,
        state=ChannelState.ACTIVE,
        state_reason=None,
        created_by=uuid4(),
        created_at=now,
        updated_at=now,
    )
    async with store.transaction() as repo:
        await repo.add_channel(channel)
    broker = InMemoryBroker()
    await broker.publish(
        EventEnvelope.new(
            "approval.decided.v1",
            producer="governance",
            tenant_id=tenant,
            data={
                "approval_id": str(uuid4()),
                "agent_id": str(agent),
                "agent_version": 4,
                "scope": "mcp",
                "decision": "rejected",
            },
        )
    )
    await broker.deliver("approval.decided.v1", service.on_approval_decided, times=3)
    async with store.transaction() as repo:
        stored = await repo.channel(tenant, channel.id)
        trail = await repo.audit(tenant, after=None, limit=10, action=None)
    await store.close()
    assert stored is not None
    assert (stored.state, stored.state_reason) == (ChannelState.DISABLED, "approval_rejected")
    assert [(a.action, a.reason) for a in trail] == [("channel.disabled", "approval_rejected")]


async def test_platform_decisions_disable_only_that_platform_and_other_actions_are_ignored(
    database_url: str, distribution: Running
) -> None:
    store = Store.connect(database_url)
    service = ChannelService(
        store=store,
        registry=_Unused(),
        gate=_Unused(),  # type: ignore[arg-type]
        probe=_Unused(),  # type: ignore[arg-type]
        settings=distribution.settings,
        cursors=CursorCodec("synthetic"),
    )
    tenant, agent = uuid4(), uuid4()
    now = datetime.now(UTC)
    made = {}
    for kind in (ChannelType.CLAUDE, ChannelType.CHATGPT):
        made[kind] = Channel(
            id=uuid4(),
            tenant_id=tenant,
            type=kind,
            agent_id=agent,
            agent_version=2,
            display_name=kind.value,
            public_mcp_url=None,
            setup_status=SetupStatus.CONFIGURED,
            state=ChannelState.ACTIVE,
            state_reason=None,
            created_by=uuid4(),
            created_at=now,
            updated_at=now,
        )
    async with store.transaction() as repo:
        for channel in made.values():
            await repo.add_channel(channel)

    def decided(scope: str, decision: str, action: str) -> EventEnvelope:
        return EventEnvelope.new(
            "approval.decided.v1",
            producer="governance",
            tenant_id=tenant,
            data={
                "approval_id": str(uuid4()),
                "agent_id": str(agent),
                "agent_version": 2,
                "scope": scope,
                "decision": decision,
                "decided_by": str(uuid4()),
                "action": action,
            },
        )

    await service.on_approval_decided(decided("general", "revoked", "agent.execute"))
    await service.on_approval_decided(decided("claude", "revoked", "agent.distribute"))
    async with store.transaction() as repo:
        states = {kind: (await repo.channel(tenant, channel.id)) for kind, channel in made.items()}
    await store.close()
    assert {kind.value: (c.state.value, c.state_reason) for kind, c in states.items() if c} == {
        "claude": ("disabled", "approval_revoked"),
        "chatgpt": ("active", None),
    }


async def test_a_stale_denial_does_not_disable_a_channel_after_a_newer_approval(
    distribution: Running, siblings: Siblings, approvals: Approvals, tokens: TokenMinter
) -> None:
    tenant = uuid4()
    agent = siblings.publish_version(tenant, SCHEMA)
    now = datetime.now(UTC)
    await approvals.decide(tenant, agent, 1, "approved", occurred_at=now)
    async with api(distribution, tokens.user(tenant)) as admin:
        body = {"type": "claude", "agent_id": str(agent), "agent_version": 1, "display_name": "c"}
        channel = (await admin.post("/channels", json=body)).json()
        earlier = now - timedelta(minutes=5)
        await approvals.decide(tenant, agent, 1, "rejected", occurred_at=earlier, mirror=False)
        after = (await admin.get(f"/channels/{channel['id']}")).json()
        disabled = (await admin.get("/audit", params={"action": "channel.disabled"})).json()
    assert (after["state"], after["state_reason"]) == ("active", None)
    assert disabled["items"] == []
    assert await approvals.projection(tenant, agent, 1) == [("mcp", "approved")]
