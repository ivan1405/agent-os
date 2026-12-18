from datetime import UTC, datetime, timedelta
from uuid import UUID

from agentos_governance.domain.model import (
    Approval,
    ApprovalStatus,
    DecisionQuery,
    DecisionReason,
    EvaluationEvidence,
    GovernedAction,
    Policy,
)
from agentos_governance.domain.rules import (
    EvaluationVerdict,
    decide,
    evaluation_verdict,
    select_policy,
)

TENANT = UUID("0b7d1c3e-5a40-4c5e-9a43-1f0a7c2e9b01")
OTHER_TENANT = UUID("6f2e8a91-3c4b-4d7e-8f10-2a9b5c6d7e02")
AGENT = UUID("7a1b2c3d-0000-4000-8000-00000000000a")
SUITE = UUID("5a170000-0000-4000-8000-000000000001")
OTHER_SUITE = UUID("5a170000-0000-4000-8000-000000000002")
POLICY_ID = UUID("b9000000-0000-4000-8000-000000000001")
APPROVAL_V1 = UUID("a9000000-0000-4000-8000-000000000001")
APPROVAL_V2 = UUID("a9000000-0000-4000-8000-000000000002")
REQUESTER = UUID("a1000000-0000-4000-8000-000000000002")
REVIEWER = UUID("a1000000-0000-4000-8000-000000000001")
DIGEST_V1 = "sha256:" + "1" * 64
T0 = datetime(2026, 12, 18, 12, 0, tzinfo=UTC)


def policy(
    scope: str = "*",
    *,
    evaluation: bool = True,
    suite: UUID | None = None,
    enabled: bool = True,
    policy_id: UUID = POLICY_ID,
) -> Policy:
    return Policy(
        id=policy_id,
        tenant_id=TENANT,
        name="Distribution needs review",
        action=GovernedAction.DISTRIBUTE,
        scope=scope,
        require_passing_evaluation=evaluation,
        evaluation_suite_id=suite,
        enabled=enabled,
        revision=3,
        created_by=REVIEWER,
        created_at=T0,
        updated_at=T0,
    )


def approval(
    *,
    approval_id: UUID = APPROVAL_V1,
    version: int = 1,
    status: ApprovalStatus = ApprovalStatus.APPROVED,
    scope: str = "general",
    tenant: UUID = TENANT,
    requested_at: datetime = T0,
) -> Approval:
    return Approval(
        id=approval_id,
        tenant_id=tenant,
        agent_id=AGENT,
        agent_version=version,
        digest=DIGEST_V1 if version == 1 else "sha256:" + "2" * 64,
        action=GovernedAction.DISTRIBUTE,
        scope=scope,
        status=status,
        justification=None,
        requested_by=REQUESTER,
        requested_at=requested_at,
        decided_by=REVIEWER if status is not ApprovalStatus.PENDING else None,
        decided_at=requested_at + timedelta(minutes=5)
        if status is not ApprovalStatus.PENDING
        else None,
        decision_note=None,
        policy_id=None,
        policy_revision=None,
        evaluation=None,
    )


def evaluation(
    outcome: str, minutes: int, suite: UUID = SUITE, number: int = 1
) -> EvaluationEvidence:
    return EvaluationEvidence(
        evaluation_id=UUID(int=number),
        suite_id=suite,
        outcome=outcome,
        passed=3 if outcome == "passed" else 2,
        failed=0 if outcome == "passed" else 1,
        occurred_at=T0 + timedelta(minutes=minutes),
    )


def query(version: int = 1, **overrides: object) -> DecisionQuery:
    values: dict[str, object] = {
        "tenant_id": TENANT,
        "agent_id": AGENT,
        "agent_version": version,
        "action": GovernedAction.DISTRIBUTE,
        "scope": "mcp",
    }
    values.update(overrides)
    return DecisionQuery(**values)  # type: ignore[arg-type]


def run(
    q: DecisionQuery,
    *,
    required: bool = True,
    licensed: bool = True,
    held: Approval | None = None,
    approvals: list[Approval] | None = None,
    policies: list[Policy] | None = None,
    evaluations: list[EvaluationEvidence] | None = None,
) -> tuple[bool, DecisionReason, UUID | None]:
    decision = decide(
        q,
        required=required,
        licensed=licensed,
        held=held,
        approvals=approvals or [],
        policies=policies or [],
        evaluations=evaluations or [],
    )
    return decision.allowed, decision.reason, decision.approval_id


def test_exact_scope_policy_wins_over_wildcard() -> None:
    wildcard = policy("*", policy_id=UUID(int=1))
    mcp = policy("mcp", policy_id=UUID(int=2))
    assert select_policy([wildcard, mcp], GovernedAction.DISTRIBUTE, "mcp") == mcp
    assert select_policy([wildcard, mcp], GovernedAction.DISTRIBUTE, "chatgpt") == wildcard
    assert select_policy([wildcard], GovernedAction.EXECUTE, "general") is None


def test_disabled_policy_is_ignored() -> None:
    assert select_policy([policy(enabled=False)], GovernedAction.DISTRIBUTE, "mcp") is None


def test_latest_evaluation_of_the_suite_decides() -> None:
    passed_then_failed = [evaluation("passed", 1, number=1), evaluation("failed", 2, number=2)]
    failed_then_passed = [evaluation("failed", 1, number=1), evaluation("passed", 2, number=2)]
    verdict, evidence = evaluation_verdict(policy(), passed_then_failed)
    assert verdict is EvaluationVerdict.FAILED
    assert evidence is not None and evidence.evaluation_id == UUID(int=2)
    verdict, evidence = evaluation_verdict(policy(), failed_then_passed)
    assert verdict is EvaluationVerdict.PASSED
    assert evidence is not None and evidence.evaluation_id == UUID(int=2)


def test_every_suite_must_pass_without_a_named_suite() -> None:
    results = [evaluation("passed", 1, SUITE, 1), evaluation("failed", 2, OTHER_SUITE, 2)]
    assert evaluation_verdict(policy(), results)[0] is EvaluationVerdict.FAILED
    assert evaluation_verdict(policy(), [])[0] is EvaluationVerdict.MISSING


def test_named_suite_ignores_other_suites() -> None:
    results = [evaluation("failed", 1, OTHER_SUITE, 1)]
    assert evaluation_verdict(policy(suite=SUITE), results)[0] is EvaluationVerdict.MISSING
    results.append(evaluation("passed", 2, SUITE, 2))
    assert evaluation_verdict(policy(suite=SUITE), results)[0] is EvaluationVerdict.PASSED


def test_tenant_without_requirement_is_allowed_even_when_unlicensed() -> None:
    assert run(query(), required=False, licensed=False) == (
        True,
        DecisionReason.NOT_REQUIRED,
        None,
    )


def test_required_but_unlicensed_is_denied() -> None:
    assert run(query(), licensed=False, approvals=[approval()]) == (
        False,
        DecisionReason.GOVERNANCE_UNLICENSED,
        None,
    )


def test_general_approval_covers_a_channel() -> None:
    assert run(query(), approvals=[approval()]) == (True, DecisionReason.APPROVED, APPROVAL_V1)


def test_channel_approval_does_not_cover_another_channel() -> None:
    chatgpt_only = approval(scope="chatgpt")
    assert run(query(), approvals=[chatgpt_only]) == (
        False,
        DecisionReason.APPROVAL_MISSING,
        None,
    )


def test_v1_approval_presented_for_v2_is_rejected() -> None:
    v1 = approval()
    assert run(query(2, approval_id=APPROVAL_V1), held=v1, approvals=[]) == (
        False,
        DecisionReason.APPROVAL_NOT_FOR_VERSION,
        APPROVAL_V1,
    )
    assert run(query(2), approvals=[]) == (False, DecisionReason.APPROVAL_MISSING, None)


def test_unknown_or_foreign_approval_id_is_not_for_this_version() -> None:
    foreign = approval(tenant=OTHER_TENANT)
    assert run(query(1, approval_id=APPROVAL_V1), held=foreign)[1] is (
        DecisionReason.APPROVAL_NOT_FOR_VERSION
    )
    assert run(query(1, approval_id=APPROVAL_V1), held=None)[1] is (
        DecisionReason.APPROVAL_NOT_FOR_VERSION
    )


def test_newest_request_status_explains_the_denial() -> None:
    rejected = approval(status=ApprovalStatus.REJECTED, requested_at=T0)
    pending = approval(
        approval_id=APPROVAL_V2,
        status=ApprovalStatus.PENDING,
        requested_at=T0 + timedelta(hours=1),
    )
    assert run(query(), approvals=[rejected, pending]) == (
        False,
        DecisionReason.APPROVAL_PENDING,
        APPROVAL_V2,
    )
    revoked = approval(status=ApprovalStatus.REVOKED)
    assert run(query(), approvals=[revoked])[1] is DecisionReason.APPROVAL_REVOKED


def test_digest_must_match_the_approved_content() -> None:
    assert run(query(digest="sha256:" + "9" * 64), approvals=[approval()])[1] is (
        DecisionReason.DIGEST_MISMATCH
    )
    assert run(query(digest=DIGEST_V1), approvals=[approval()])[0] is True


def test_current_policy_requires_a_passing_evaluation() -> None:
    policies = [policy()]
    assert run(query(), approvals=[approval()], policies=policies)[1] is (
        DecisionReason.EVALUATION_MISSING
    )
    failing = [evaluation("passed", 1, number=1), evaluation("failed", 2, number=2)]
    assert run(query(), approvals=[approval()], policies=policies, evaluations=failing)[1] is (
        DecisionReason.EVALUATION_FAILED
    )
    passing = [*failing, evaluation("passed", 3, number=3)]
    decision = decide(
        query(),
        required=True,
        licensed=True,
        held=None,
        approvals=[approval()],
        policies=policies,
        evaluations=passing,
    )
    assert (decision.allowed, decision.policy_id, decision.policy_revision) == (True, POLICY_ID, 3)
