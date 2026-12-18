"""Governance domain values. Pure data, no I/O."""

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import UUID

GENERAL_SCOPE = "general"
ANY_SCOPE = "*"


class GovernedAction(StrEnum):
    EXECUTE = "agent.execute"
    DISTRIBUTE = "agent.distribute"
    LIST = "agent.list"


class ApprovalStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVOKED = "revoked"


class DecisionReason(StrEnum):
    NOT_REQUIRED = "not_required"
    APPROVED = "approved"
    GOVERNANCE_UNLICENSED = "governance_unlicensed"
    APPROVAL_MISSING = "approval_missing"
    APPROVAL_PENDING = "approval_pending"
    APPROVAL_REJECTED = "approval_rejected"
    APPROVAL_REVOKED = "approval_revoked"
    APPROVAL_NOT_FOR_VERSION = "approval_not_for_version"
    DIGEST_MISMATCH = "digest_mismatch"
    EVALUATION_MISSING = "evaluation_missing"
    EVALUATION_FAILED = "evaluation_failed"


@dataclass(frozen=True, slots=True)
class Policy:
    id: UUID
    tenant_id: UUID
    name: str
    action: GovernedAction
    scope: str
    require_passing_evaluation: bool
    evaluation_suite_id: UUID | None
    enabled: bool
    revision: int
    created_by: UUID
    created_at: datetime
    updated_at: datetime


@dataclass(frozen=True, slots=True)
class EvaluationEvidence:
    evaluation_id: UUID
    suite_id: UUID
    outcome: str
    passed: int
    failed: int
    occurred_at: datetime


@dataclass(frozen=True, slots=True)
class Approval:
    id: UUID
    tenant_id: UUID
    agent_id: UUID
    agent_version: int
    digest: str | None
    action: GovernedAction
    scope: str
    status: ApprovalStatus
    justification: str | None
    requested_by: UUID
    requested_at: datetime
    decided_by: UUID | None
    decided_at: datetime | None
    decision_note: str | None
    policy_id: UUID | None
    policy_revision: int | None
    evaluation: EvaluationEvidence | None


@dataclass(frozen=True, slots=True)
class PublishedVersion:
    agent_id: UUID
    version: int
    digest: str


@dataclass(frozen=True, slots=True)
class DecisionQuery:
    tenant_id: UUID
    agent_id: UUID
    agent_version: int
    action: GovernedAction
    scope: str = GENERAL_SCOPE
    digest: str | None = None
    approval_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class Decision:
    allowed: bool
    required: bool
    reason: DecisionReason
    approval_id: UUID | None = None
    policy_id: UUID | None = None
    policy_revision: int | None = None
