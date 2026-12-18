from uuid import UUID

import pytest

from agentos_runtime.application.access import authorize_launch
from agentos_runtime.application.ports import Actor, DependencyUnavailable, LaunchDenied
from tests.conftest import BUILDER, OTHER_TENANT, TENANT
from tests.fakes import AGENT, FakeGovernance, FakeRegistry, FakeRequirements, definition, digest_of

ACTOR = Actor(UUID(BUILDER), "builder")
DIGEST = digest_of(definition())


class Setup:
    def __init__(self) -> None:
        self.registry, self.requirements = FakeRegistry(), FakeRequirements()
        self.governance = FakeGovernance()
        for tenant in (TENANT, OTHER_TENANT):
            self.registry.publish(tenant, definition())

    async def launch(self, tenant: UUID = TENANT) -> str:
        published = await authorize_launch(
            self.registry,
            self.requirements,
            self.governance,
            tenant_id=tenant,
            agent_id=AGENT,
            version=1,
            actor=ACTOR,
        )
        return published.digest


async def test_tenants_without_the_rule_never_ask_governance() -> None:
    s = Setup()
    s.requirements.require(TENANT, "agent.distribute")
    s.governance.available = False
    assert await s.launch() == DIGEST
    assert s.governance.calls == []


async def test_approval_must_match_exact_version_and_digest() -> None:
    s = Setup()
    s.requirements.require(TENANT, "agent.execute")
    with pytest.raises(LaunchDenied) as missing:
        await s.launch()
    assert (missing.value.reason, missing.value.detail) == ("approval_required", "approval_missing")
    s.governance.approve(TENANT, 1, "sha256:" + "0" * 64)
    with pytest.raises(LaunchDenied) as mismatch:
        await s.launch()
    assert mismatch.value.detail == "digest_mismatch"
    s.governance.approve(TENANT, 1, DIGEST)
    assert await s.launch() == DIGEST
    assert s.governance.calls[-1] == (TENANT, AGENT, 1, "agent.execute", DIGEST)


async def test_governance_doubt_denies_only_tenants_with_the_rule() -> None:
    s = Setup()
    s.requirements.require(TENANT, "agent.execute")
    s.governance.approve(TENANT, 1, DIGEST)
    s.governance.available = False
    with pytest.raises(DependencyUnavailable) as down:
        await s.launch()
    assert down.value.dependency == "governance"
    assert await s.launch(OTHER_TENANT) == DIGEST


async def test_unknown_requirements_deny_everyone() -> None:
    s = Setup()
    s.requirements.available = False
    for tenant in (TENANT, OTHER_TENANT):
        with pytest.raises(DependencyUnavailable) as down:
            await s.launch(tenant)
        assert down.value.dependency == "identity"


async def test_registry_denial_comes_first() -> None:
    s = Setup()
    s.requirements.require(TENANT, "agent.execute")
    s.registry.withdraw(TENANT, 1)
    with pytest.raises(LaunchDenied) as denied:
        await s.launch()
    assert (denied.value.reason, denied.value.detail) == ("version_withdrawn", None)
    assert s.governance.calls == []
