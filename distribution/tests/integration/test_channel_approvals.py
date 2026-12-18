"""Exposing a version on a platform (external verification, publication) is gated by governance
for that platform's scope, against real PostgreSQL. Ports distribution does not own are faked."""

from collections.abc import Awaitable, Callable
from dataclasses import replace
from typing import Any
from uuid import UUID, uuid4

import pytest
from agentos_auth import Principal

from agentos_distribution.adapters.db import Store
from agentos_distribution.application.approval_gate import ApprovalGate
from agentos_distribution.application.channel_service import ChannelService
from agentos_distribution.application.cursors import CursorCodec
from agentos_distribution.application.errors import DistributionError
from agentos_distribution.application.ports import AgentVersion, GovernanceDecision, ProbeResult
from agentos_distribution.domain.channels import ChannelState, ChannelType, SetupStatus
from tests.integration.helpers import Running, bearer, mcp_client, text_of

pytestmark = pytest.mark.integration

DIGEST = "sha256:" + "a" * 64
LISTING = "https://claude.ai/directory/synthetic"


class Registry:
    def __init__(self, version: AgentVersion) -> None:
        self.version = version

    async def agent_version(self, tenant_id: UUID, agent_id: UUID, version: int) -> Any:
        found = (agent_id, version) == (self.version.agent_id, self.version.version)
        return self.version if found else None


class Probe:
    def __init__(self) -> None:
        self.urls: list[str] = []
        self.public: list[bool] = []
        self.during: Callable[[str], Awaitable[None]] | None = None

    async def probe(
        self, url: str, token: str, agent_id: UUID, version: int, *, public: bool = False
    ) -> ProbeResult:
        self.urls.append(url)
        self.public.append(public)
        if self.during is not None:
            await self.during(token)
        return ProbeResult(True, None, ("get_run_status", "invoke_agent", "list_agents"), True, 4)


class Requirements:
    def __init__(self, actions: frozenset[str]) -> None:
        self.actions = actions

    async def required_actions(self, tenant_id: UUID) -> frozenset[str]:
        return self.actions


class Governance:
    def __init__(self) -> None:
        self.approved: set[str] = set()
        self.calls: list[tuple[str, str, str]] = []

    async def decide(
        self, tenant_id: UUID, agent_id: UUID, agent_version: int, **query: str
    ) -> GovernanceDecision:
        self.calls.append((query["action"], query["scope"], query["digest"]))
        allowed = query["scope"] in self.approved
        return GovernanceDecision(allowed, "approved" if allowed else "approval_missing")


async def _service(
    database_url: str, distribution: Running, actions: frozenset[str]
) -> tuple[ChannelService, Store, Governance, Probe, UUID]:
    agent = uuid4()
    version = AgentVersion(agent, 1, "Synthetic", "", DIGEST, "published", {"type": "object"})
    store = Store.connect(database_url)
    governance, probe = Governance(), Probe()
    service = ChannelService(
        store=store,
        registry=Registry(version),
        gate=ApprovalGate(Requirements(actions), governance),  # type: ignore[arg-type]
        probe=probe,
        settings=replace(distribution.settings, external_calls=True),
        cursors=CursorCodec("synthetic"),
    )
    return service, store, governance, probe, agent


def _admin() -> Principal:
    return Principal(subject=str(uuid4()), kind="user", tenant_id=uuid4(), role="admin")


async def test_external_verification_and_publication_need_platform_approval(
    database_url: str, distribution: Running
) -> None:
    service, store, governance, probe, agent = await _service(
        database_url, distribution, frozenset({"agent.distribute"})
    )
    admin = _admin()
    governance.approved.add("mcp")
    try:
        channel = await service.create(
            admin,
            channel_type=ChannelType.CLAUDE,
            agent_id=agent,
            agent_version=1,
            display_name="Claude",
            public_mcp_url="https://agents.example.com/mcp/v1",
        )
        local, _ = await service.test(admin, channel.id, "local")
        assert local.setup_status is SetupStatus.LOCALLY_VERIFIED

        with pytest.raises(DistributionError) as denied:
            await service.test(admin, channel.id, "external")
        assert (denied.value.status, denied.value.reason, denied.value.message) == (
            403,
            "approval_missing",
            "This agent version is not approved for distribution on Claude.",
        )
        assert probe.urls == [distribution.settings.local_mcp_url]

        governance.approved.add("claude")
        external, evidence = await service.test(admin, channel.id, "external")
        assert (external.setup_status, evidence.details["endpoint_host"]) == (
            SetupStatus.EXTERNALLY_VERIFIED,
            "agents.example.com",
        )

        governance.approved.discard("claude")
        with pytest.raises(DistributionError) as unapproved:
            await service.record_publication(admin, channel.id, LISTING)
        assert (unapproved.value.status, unapproved.value.reason) == (403, "approval_missing")

        governance.approved.add("claude")
        published, _ = await service.record_publication(admin, channel.id, LISTING)
        assert published.setup_status is SetupStatus.PUBLISHED
        assert (
            governance.calls
            == [("agent.distribute", "mcp", DIGEST)] + [("agent.distribute", "claude", DIGEST)] * 4
        )
    finally:
        await store.close()


async def test_tenants_without_the_rule_expose_without_governance(
    database_url: str, distribution: Running
) -> None:
    service, store, governance, _, agent = await _service(database_url, distribution, frozenset())
    admin = _admin()
    try:
        channel = await service.create(
            admin,
            channel_type=ChannelType.COPILOT,
            agent_id=agent,
            agent_version=1,
            display_name="Copilot",
            public_mcp_url="https://agents.example.com/mcp/v1",
        )
        await service.test(admin, channel.id, "local")
        external, _ = await service.test(admin, channel.id, "external")
        assert external.setup_status is SetupStatus.EXTERNALLY_VERIFIED
        assert governance.calls == []
    finally:
        await store.close()


async def test_configuring_and_re_enabling_a_channel_need_mcp_approval(
    database_url: str, distribution: Running
) -> None:
    service, store, governance, _, agent = await _service(
        database_url, distribution, frozenset({"agent.distribute"})
    )
    admin = _admin()
    fields = {
        "channel_type": ChannelType.MCP,
        "agent_id": agent,
        "agent_version": 1,
        "display_name": "Local client",
        "public_mcp_url": None,
    }
    try:
        with pytest.raises(DistributionError) as denied:
            await service.create(admin, **fields)  # type: ignore[arg-type]
        assert (denied.value.status, denied.value.message, denied.value.details) == (
            403,
            "This agent version is not approved for distribution over MCP.",
            [{"field": "agent_version", "issue": "approval_missing"}],
        )
        governance.approved.add("mcp")
        channel = await service.create(admin, **fields)  # type: ignore[arg-type]
        await service.disable(admin, channel.id)
        governance.approved.clear()
        with pytest.raises(DistributionError) as again:
            await service.enable(admin, channel.id)
        assert (again.value.status, again.value.reason) == (403, "approval_missing")
        governance.approved.add("mcp")
        assert (await service.enable(admin, channel.id)).state is ChannelState.ACTIVE
        assert [scope for _, scope, _ in governance.calls] == ["mcp"] * 4
    finally:
        await store.close()


async def test_connection_test_credentials_cannot_start_or_read_runs(
    database_url: str, distribution: Running
) -> None:
    service, store, _, probe, agent = await _service(database_url, distribution, frozenset())
    admin = _admin()
    seen: list[str] = []

    async def use_token(token: str) -> None:
        async with mcp_client(distribution.mcp_url, bearer(token)) as client:
            arguments = {"agent_id": str(agent), "version": 1, "input": {}}
            invoked = await client.call_tool("invoke_agent", arguments)
            status = await client.call_tool("get_run_status", {"run_id": "run_synthetic"})
        seen.extend([text_of(invoked), text_of(status)])

    probe.during = use_token
    try:
        channel = await service.create(
            admin,
            channel_type=ChannelType.MCP,
            agent_id=agent,
            agent_version=1,
            display_name="Custom",
            public_mcp_url=None,
        )
        await service.test(admin, channel.id, "local")
    finally:
        await store.close()
    assert seen == ["credential_scope: Connection-test credentials can only list agents."] * 2


async def test_external_evidence_is_refused_when_the_url_changes_during_the_test(
    database_url: str, distribution: Running
) -> None:
    service, store, _, probe, agent = await _service(database_url, distribution, frozenset())
    admin = _admin()
    try:
        channel = await service.create(
            admin,
            channel_type=ChannelType.CLAUDE,
            agent_id=agent,
            agent_version=1,
            display_name="Claude",
            public_mcp_url="https://agents.example.com/mcp/v1",
        )
        await service.test(admin, channel.id, "local")

        async def change_url(_: str) -> None:
            await service.update(
                admin,
                channel.id,
                display_name=None,
                public_mcp_url="https://other.example.com/mcp/v1",
                public_mcp_url_set=True,
            )

        probe.during = change_url
        with pytest.raises(DistributionError) as changed:
            await service.test(admin, channel.id, "external")
        assert (changed.value.status, changed.value.reason) == (409, "channel_changed")
        assert probe.urls[1:] == ["https://agents.example.com/mcp/v1"]
        assert probe.public == [False, True]
    finally:
        await store.close()
