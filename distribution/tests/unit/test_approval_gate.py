from uuid import UUID, uuid4

import pytest

from agentos_distribution.application.approval_gate import ApprovalGate, GateResult
from agentos_distribution.application.errors import DistributionError
from agentos_distribution.application.ports import DependencyUnavailableError, GovernanceDecision

TENANT, AGENT = uuid4(), uuid4()
DIGEST = "sha256:" + "b" * 64


class Requirements:
    def __init__(self, actions: frozenset[str] | None) -> None:
        self.actions = actions

    async def required_actions(self, tenant_id: UUID) -> frozenset[str]:
        if self.actions is None:
            raise DependencyUnavailableError("identity")
        return self.actions


class Governance:
    def __init__(self, decision: GovernanceDecision | None) -> None:
        self.decision = decision
        self.calls: list[dict[str, object]] = []

    async def decide(
        self, tenant_id: UUID, agent_id: UUID, agent_version: int, **query: str
    ) -> GovernanceDecision:
        self.calls.append({"agent_version": agent_version, **query})
        if self.decision is None:
            raise DependencyUnavailableError("governance")
        return self.decision


async def check(gate: ApprovalGate, **extra: bool) -> GateResult:
    return await gate.check(TENANT, AGENT, 3, scope="claude", digest=DIGEST, **extra)


async def test_tenants_without_the_rule_never_ask_governance() -> None:
    governance = Governance(None)
    gate = ApprovalGate(Requirements(frozenset({"agent.execute"})), governance)
    assert await check(gate) == GateResult(allowed=True, required=False, reason="not_required")
    assert governance.calls == []


async def test_required_tenants_follow_governance_for_the_exact_version() -> None:
    governance = Governance(GovernanceDecision(True, "approved"))
    gate = ApprovalGate(Requirements(frozenset({"agent.distribute"})), governance)
    assert await check(gate) == GateResult(allowed=True, required=True, reason="approved")
    assert governance.calls == [
        {"agent_version": 3, "action": "agent.distribute", "scope": "claude", "digest": DIGEST}
    ]


@pytest.mark.parametrize(
    ("reason", "expected"),
    [
        ("approval_revoked", "approval_revoked"),
        ("digest_mismatch", "digest_mismatch"),
        ("something new", "approval_denied"),
    ],
)
async def test_denials_keep_only_known_reasons(reason: str, expected: str) -> None:
    gate = ApprovalGate(
        Requirements(frozenset({"agent.distribute"})), Governance(GovernanceDecision(False, reason))
    )
    assert await check(gate) == GateResult(allowed=False, required=True, reason=expected)


async def test_a_known_requirement_skips_the_lookup() -> None:
    gate = ApprovalGate(Requirements(None), Governance(GovernanceDecision(True, "approved")))
    assert (await check(gate, required=True)).allowed is True
    assert (await check(gate, required=False)).reason == "not_required"


@pytest.mark.parametrize(
    ("actions", "decision", "reason"),
    [
        (None, GovernanceDecision(True, "approved"), "identity_unavailable"),
        (frozenset({"agent.distribute"}), None, "governance_unavailable"),
    ],
)
async def test_outages_fail_closed(
    actions: frozenset[str] | None, decision: GovernanceDecision | None, reason: str
) -> None:
    gate = ApprovalGate(Requirements(actions), Governance(decision))
    with pytest.raises(DistributionError) as denied:
        await check(gate)
    assert (denied.value.status, denied.value.code, denied.value.reason) == (
        503,
        "dependency_unavailable",
        reason,
    )
