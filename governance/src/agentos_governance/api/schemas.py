from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from agentos_governance.application.service import AuditEntry
from agentos_governance.domain.model import (
    Approval,
    ApprovalStatus,
    Decision,
    DecisionReason,
    GovernedAction,
    Policy,
)

Scope = Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9-]{0,39}$")]
PolicyScope = Annotated[str, StringConstraints(pattern=r"^(\*|[a-z][a-z0-9-]{0,39})$")]
Digest = Annotated[str, StringConstraints(pattern=r"^sha256:[0-9a-f]{64}$")]
Note = Annotated[str, StringConstraints(max_length=2000)]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class RequirementsOut(Strict):
    tenant_id: UUID
    required_actions: list[GovernedAction]
    source: Literal["identity", "static"]


class PolicyIn(Strict):
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    action: GovernedAction
    scope: PolicyScope = "*"
    require_passing_evaluation: bool = False
    evaluation_suite_id: UUID | None = None
    enabled: bool = True


class PolicyUpdateIn(Strict):
    name: Annotated[str, StringConstraints(min_length=1, max_length=120)]
    require_passing_evaluation: bool
    evaluation_suite_id: UUID | None = None
    enabled: bool


class PolicyOut(Strict):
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

    @classmethod
    def of(cls, policy: Policy) -> "PolicyOut":
        return cls.model_validate(policy, from_attributes=True)


class PolicyPage(Strict):
    items: list[PolicyOut]
    next_cursor: str | None


class ApprovalIn(Strict):
    agent_id: UUID
    agent_version: Annotated[int, Field(ge=1)]
    action: GovernedAction
    scope: Scope = "general"
    digest: Digest | None = None
    justification: Note | None = None


class DecisionIn(Strict):
    decision: Literal["approved", "rejected"]
    note: Note | None = None


class RevocationIn(Strict):
    note: Note | None = None


class EvaluationEvidenceOut(Strict):
    evaluation_id: UUID
    suite_id: UUID
    outcome: Literal["passed", "failed", "error"]
    passed: int
    failed: int
    occurred_at: datetime


class ApprovalOut(Strict):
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
    evaluation: EvaluationEvidenceOut | None

    @classmethod
    def of(cls, approval: Approval) -> "ApprovalOut":
        return cls.model_validate(approval, from_attributes=True)


class ApprovalPage(Strict):
    items: list[ApprovalOut]
    next_cursor: str | None


class AuditOut(Strict):
    id: UUID
    tenant_id: UUID
    occurred_at: datetime
    actor: str
    action: str
    resource_type: Literal["policy", "approval"]
    resource_id: UUID
    details: dict[str, Any]
    correlation_id: str | None

    @classmethod
    def of(cls, entry: AuditEntry) -> "AuditOut":
        return cls.model_validate(entry, from_attributes=True)


class AuditPage(Strict):
    items: list[AuditOut]
    next_cursor: str | None


class DecisionQueryIn(Strict):
    tenant_id: UUID
    agent_id: UUID
    agent_version: Annotated[int, Field(ge=1)]
    action: GovernedAction
    scope: Scope = "general"
    digest: Digest | None = None
    approval_id: UUID | None = None


class DecisionOut(Strict):
    allowed: bool
    required: bool
    reason: DecisionReason
    approval_id: UUID | None
    policy_id: UUID | None
    policy_revision: int | None
    checked_at: datetime

    @classmethod
    def of(cls, decision: Decision, checked_at: datetime) -> "DecisionOut":
        return cls(
            allowed=decision.allowed,
            required=decision.required,
            reason=decision.reason,
            approval_id=decision.approval_id,
            policy_id=decision.policy_id,
            policy_revision=decision.policy_revision,
            checked_at=checked_at,
        )
