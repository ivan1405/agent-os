from uuid import UUID

import pytest

from agentos_runtime.application.access import authorize_launch
from agentos_runtime.application.ports import Actor, DependencyUnavailable, LaunchDenied
from tests.conftest import BUILDER, TENANT
from tests.fakes import AGENT, FakeGovernance, FakeRegistry, definition, digest_of

ACTOR = Actor(UUID(BUILDER), "builder")


class Licensing:
    def __init__(self, active: bool | None = True) -> None:
        self.state = active

    async def active(self, tenant_id: UUID, entitlement: str) -> bool:
        if self.state is None:
            raise DependencyUnavailable("licensing")
        return self.state


async def _launch(
    registry: FakeRegistry, governance: FakeGovernance, licensing: Licensing | None = None
) -> str:
    published = await authorize_launch(
        registry,
        governance,
        licensing or Licensing(),
        tenant_id=TENANT,
        agent_id=AGENT,
        version=1,
        actor=ACTOR,
    )
    return published.digest


async def test_no_approval_needed_never_asks_governance() -> None:
    registry, governance = FakeRegistry(), FakeGovernance()
    registry.publish(TENANT, definition())
    assert await _launch(registry, governance) == digest_of(definition())
    assert governance.calls == 0


async def test_approval_must_match_exact_version_and_digest() -> None:
    registry, governance = FakeRegistry(), FakeGovernance()
    registry.publish(TENANT, definition())
    registry.approval_required.add(TENANT)
    with pytest.raises(LaunchDenied) as denied:
        await _launch(registry, governance)
    assert denied.value.reason == "approval_required"
    governance.approve(TENANT, 1, "sha256:" + "0" * 64)
    with pytest.raises(LaunchDenied):
        await _launch(registry, governance)
    governance.approve(TENANT, 1, digest_of(definition()))
    assert await _launch(registry, governance) == digest_of(definition())


async def test_governance_doubt_denies() -> None:
    registry, governance = FakeRegistry(), FakeGovernance()
    registry.publish(TENANT, definition())
    registry.approval_required.add(TENANT)
    governance.available = False
    with pytest.raises(DependencyUnavailable) as unavailable:
        await _launch(registry, governance)
    assert unavailable.value.dependency == "governance"
    with pytest.raises(LaunchDenied) as unlicensed:
        await _launch(registry, governance, Licensing(active=False))
    assert unlicensed.value.reason == "approval_unavailable"
    with pytest.raises(DependencyUnavailable):
        await _launch(registry, governance, Licensing(active=None))
