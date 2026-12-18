"""Approval rules: policy selection, evaluation prerequisites and the request-path decision."""

from collections.abc import Iterable, Sequence
from enum import StrEnum
from uuid import UUID

from agentos_governance.domain.model import (
    ANY_SCOPE,
    GENERAL_SCOPE,
    Approval,
    ApprovalStatus,
    Decision,
    DecisionQuery,
    DecisionReason,
    EvaluationEvidence,
    GovernedAction,
    Policy,
)


class EvaluationVerdict(StrEnum):
    PASSED = "passed"
    MISSING = "evaluation_missing"
    FAILED = "evaluation_failed"


def select_policy(policies: Iterable[Policy], action: GovernedAction, scope: str) -> Policy | None:
    """The most specific enabled policy: an exact scope wins over `*`."""
    candidates = [p for p in policies if p.enabled and p.action == action]
    for wanted in (scope, ANY_SCOPE):
        for policy in candidates:
            if policy.scope == wanted:
                return policy
    return None


def evaluation_verdict(
    policy: Policy, evaluations: Sequence[EvaluationEvidence]
) -> tuple[EvaluationVerdict, EvaluationEvidence | None]:
    """Whether the version's latest evaluations satisfy the policy.

    With a suite, the latest result of that suite must have passed. Without one, at least one
    evaluation must exist and the latest result of every suite must have passed.
    """
    relevant = [
        e
        for e in evaluations
        if policy.evaluation_suite_id is None or e.suite_id == policy.evaluation_suite_id
    ]
    latest: dict[UUID, EvaluationEvidence] = {}
    for item in sorted(relevant, key=lambda e: (e.occurred_at, str(e.evaluation_id))):
        latest[item.suite_id] = item
    if not latest:
        return EvaluationVerdict.MISSING, None
    ordered = sorted(latest.values(), key=lambda e: (e.occurred_at, str(e.evaluation_id)))
    failing = [e for e in ordered if e.outcome != "passed"]
    if failing:
        return EvaluationVerdict.FAILED, failing[-1]
    return EvaluationVerdict.PASSED, ordered[-1]


def scope_covers(approval_scope: str, requested_scope: str) -> bool:
    return approval_scope in (requested_scope, GENERAL_SCOPE)


def binds(approval: Approval, query: DecisionQuery) -> bool:
    """True when the approval was granted for exactly this agent, version, action and scope."""
    return (
        approval.tenant_id == query.tenant_id
        and approval.agent_id == query.agent_id
        and approval.agent_version == query.agent_version
        and approval.action == query.action
        and scope_covers(approval.scope, query.scope)
    )


_STATUS_REASON = {
    ApprovalStatus.PENDING: DecisionReason.APPROVAL_PENDING,
    ApprovalStatus.REJECTED: DecisionReason.APPROVAL_REJECTED,
    ApprovalStatus.REVOKED: DecisionReason.APPROVAL_REVOKED,
}


def decide(
    query: DecisionQuery,
    *,
    required: bool,
    licensed: bool,
    held: Approval | None,
    approvals: Sequence[Approval],
    policies: Sequence[Policy],
    evaluations: Sequence[EvaluationEvidence],
) -> Decision:
    """Answer "is this exact version approved for this action and scope". Deny by default.

    `held` is the approval named by `query.approval_id` (None if absent or unknown in the tenant);
    `approvals` are the tenant's requests for this agent; `evaluations` are this version's results.
    """
    if not required:
        return Decision(allowed=True, required=False, reason=DecisionReason.NOT_REQUIRED)
    policy = select_policy(policies, query.action, query.scope)
    policy_id = policy.id if policy else None
    revision = policy.revision if policy else None

    def deny(reason: DecisionReason, approval_id: UUID | None = None) -> Decision:
        return Decision(False, True, reason, approval_id, policy_id, revision)

    if not licensed:
        return deny(DecisionReason.GOVERNANCE_UNLICENSED)
    if query.approval_id is not None:
        if held is None or not binds(held, query):
            return deny(DecisionReason.APPROVAL_NOT_FOR_VERSION, query.approval_id)
        candidates: list[Approval] = [held]
    else:
        candidates = [a for a in approvals if binds(a, query)]
    approved = sorted(
        (a for a in candidates if a.status == ApprovalStatus.APPROVED),
        key=lambda a: (a.decided_at or a.requested_at, str(a.id)),
    )
    if not approved:
        if not candidates:
            return deny(DecisionReason.APPROVAL_MISSING)
        newest = max(candidates, key=lambda a: (a.requested_at, str(a.id)))
        return deny(_STATUS_REASON[newest.status], newest.id)
    approval = approved[-1]
    if query.digest is not None and approval.digest != query.digest:
        return deny(DecisionReason.DIGEST_MISMATCH, approval.id)
    if policy is not None and policy.require_passing_evaluation:
        verdict, _ = evaluation_verdict(policy, evaluations)
        if verdict is not EvaluationVerdict.PASSED:
            return deny(DecisionReason(verdict.value), approval.id)
    return Decision(True, True, DecisionReason.APPROVED, approval.id, policy_id, revision)
