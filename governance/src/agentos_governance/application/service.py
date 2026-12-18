"""Governance use cases. Every operation is scoped to the caller's tenant."""

import hashlib
import json
import logging
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID, uuid4

from agentos_messaging import EventEnvelope
from agentos_messaging.outbox import claim, enqueue
from agentos_service_kit import current_correlation_id
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from agentos_governance.adapters import repository as repo
from agentos_governance.adapters.cursor import CursorCodec
from agentos_governance.adapters.tables import event_inbox, event_outbox
from agentos_governance.application.errors import (
    BadRequestError,
    ConflictError,
    DependencyUnavailableError,
    ForbiddenError,
    NotFoundError,
    PreconditionFailedError,
    ValidationFailedError,
)
from agentos_governance.application.ports import (
    ApprovalRequirements,
    Clock,
    GovernanceLicense,
    PortUnavailableError,
)
from agentos_governance.domain.model import (
    GENERAL_SCOPE,
    Approval,
    ApprovalStatus,
    Decision,
    DecisionQuery,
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

MODULE_ID = "governance"
_log = logging.getLogger("agentos.governance")


def utcnow() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True, slots=True)
class Actor:
    tenant_id: UUID
    user_id: UUID

    @property
    def audit_name(self) -> str:
        return str(self.user_id)


@dataclass(frozen=True, slots=True)
class Page[T]:
    items: list[T]
    next_cursor: str | None


@dataclass(frozen=True, slots=True)
class NewPolicy:
    name: str
    action: GovernedAction
    scope: str = "*"
    require_passing_evaluation: bool = False
    evaluation_suite_id: UUID | None = None
    enabled: bool = True


@dataclass(frozen=True, slots=True)
class PolicyChanges:
    name: str
    require_passing_evaluation: bool
    enabled: bool
    evaluation_suite_id: UUID | None = None


@dataclass(frozen=True, slots=True)
class NewApproval:
    agent_id: UUID
    agent_version: int
    action: GovernedAction
    scope: str = GENERAL_SCOPE
    digest: str | None = None
    justification: str | None = None


@dataclass(frozen=True, slots=True)
class AuditEntry:
    id: UUID
    tenant_id: UUID
    occurred_at: datetime
    actor: str
    action: str
    resource_type: str
    resource_id: UUID
    details: dict[str, Any]
    correlation_id: str | None


class _VersionPublished(BaseModel):
    model_config = ConfigDict(extra="ignore")
    agent_id: UUID
    version: int = Field(ge=1)
    digest: str = Field(pattern=r"^sha256:[0-9a-f]{64}$")
    kind: Literal["native", "external"]
    published_by: UUID


class _EvaluationCompleted(BaseModel):
    model_config = ConfigDict(extra="ignore")
    evaluation_id: UUID
    agent_id: UUID
    agent_version: int = Field(ge=1)
    suite_id: UUID
    outcome: Literal["passed", "failed", "error"]
    passed: int = Field(ge=0)
    failed: int = Field(ge=0)


def _constraint(exc: IntegrityError) -> str | None:
    diag = getattr(exc.orig, "diag", None)
    return getattr(diag, "constraint_name", None)


class GovernanceService:
    def __init__(
        self,
        engine: AsyncEngine,
        requirements: ApprovalRequirements,
        license: GovernanceLicense,
        cursors: CursorCodec,
        clock: Clock = utcnow,
    ) -> None:
        self._engine = engine
        self._requirements = requirements
        self._license = license
        self._cursors = cursors
        self._clock = clock

    # Cursors -----------------------------------------------------------------

    def _after(self, cursor: str | None, tenant_id: UUID, listing: str) -> repo.Keyset | None:
        if cursor is None:
            return None
        values = self._cursors.decode(cursor, tenant_id, listing)
        try:
            return datetime.fromisoformat(values[0]), UUID(values[1])
        except (ValueError, IndexError) as exc:
            raise BadRequestError("The cursor is invalid.") from exc

    def _page[T](
        self, rows: list[T], limit: int, tenant_id: UUID, listing: str, key: Any
    ) -> Page[T]:
        if len(rows) <= limit:
            return Page(rows, None)
        items = rows[:limit]
        stamp, ident = key(items[-1])
        return Page(
            items, self._cursors.encode(tenant_id, listing, [stamp.isoformat(), str(ident)])
        )

    # Audit and events ---------------------------------------------------------

    async def _audit(
        self,
        conn: AsyncConnection,
        tenant_id: UUID,
        actor: str,
        action: str,
        resource_type: str,
        resource_id: UUID,
        details: Mapping[str, Any],
    ) -> None:
        await repo.insert_audit(
            conn,
            {
                "id": uuid4(),
                "tenant_id": tenant_id,
                "occurred_at": self._clock(),
                "actor": actor,
                "action": action,
                "resource_type": resource_type,
                "resource_id": resource_id,
                "details": dict(details),
                "correlation_id": current_correlation_id(),
            },
        )

    async def _publish_decision(self, conn: AsyncConnection, approval: Approval) -> None:
        assert approval.decided_by is not None
        envelope = EventEnvelope.new(
            "approval.decided.v1",
            producer=MODULE_ID,
            tenant_id=approval.tenant_id,
            correlation_id=current_correlation_id(),
            data={
                "approval_id": str(approval.id),
                "agent_id": str(approval.agent_id),
                "agent_version": approval.agent_version,
                "decision": approval.status.value,
                "scope": approval.scope,
                "decided_by": str(approval.decided_by),
                "action": approval.action.value,
                "digest": approval.digest,
            },
        )
        await enqueue(conn, event_outbox, envelope)

    # Requirements ---------------------------------------------------------------

    async def required_actions(self, tenant_id: UUID) -> frozenset[GovernedAction]:
        try:
            return await self._requirements.required_actions(tenant_id)
        except PortUnavailableError as exc:
            raise DependencyUnavailableError("Core approval settings") from exc

    @property
    def requirements_source(self) -> str:
        return self._requirements.source

    # Policies ------------------------------------------------------------------

    async def list_policies(self, tenant_id: UUID, cursor: str | None, limit: int) -> Page[Policy]:
        after = self._after(cursor, tenant_id, "policies")
        async with self._engine.connect() as conn:
            rows = await repo.list_policies(conn, tenant_id, after, limit)
        return self._page(rows, limit, tenant_id, "policies", lambda p: (p.created_at, p.id))

    async def get_policy(self, tenant_id: UUID, policy_id: UUID) -> Policy:
        async with self._engine.connect() as conn:
            policy = await repo.get_policy(conn, tenant_id, policy_id)
        if policy is None:
            raise NotFoundError("Policy not found.")
        return policy

    async def create_policy(self, actor: Actor, data: NewPolicy) -> Policy:
        now = self._clock()
        policy = Policy(
            id=uuid4(),
            tenant_id=actor.tenant_id,
            name=data.name,
            action=data.action,
            scope=data.scope,
            require_passing_evaluation=data.require_passing_evaluation,
            evaluation_suite_id=data.evaluation_suite_id,
            enabled=data.enabled,
            revision=1,
            created_by=actor.user_id,
            created_at=now,
            updated_at=now,
        )
        try:
            async with self._engine.begin() as conn:
                await repo.insert_policy(
                    conn,
                    {
                        "id": policy.id,
                        "tenant_id": policy.tenant_id,
                        "name": policy.name,
                        "action": policy.action.value,
                        "scope": policy.scope,
                        "require_passing_evaluation": policy.require_passing_evaluation,
                        "evaluation_suite_id": policy.evaluation_suite_id,
                        "enabled": policy.enabled,
                        "revision": policy.revision,
                        "created_by": policy.created_by,
                        "created_at": now,
                        "updated_at": now,
                    },
                )
                await self._audit(
                    conn,
                    actor.tenant_id,
                    actor.audit_name,
                    "policy.created",
                    "policy",
                    policy.id,
                    self._policy_details(policy),
                )
        except IntegrityError as exc:
            raise ConflictError("A policy for this action and scope already exists.") from exc
        return policy

    @staticmethod
    def _policy_details(policy: Policy) -> dict[str, Any]:
        return {
            "action": policy.action.value,
            "scope": policy.scope,
            "revision": policy.revision,
            "require_passing_evaluation": policy.require_passing_evaluation,
            "evaluation_suite_id": str(policy.evaluation_suite_id)
            if policy.evaluation_suite_id
            else None,
            "enabled": policy.enabled,
        }

    async def update_policy(self, actor: Actor, policy_id: UUID, data: PolicyChanges) -> Policy:
        async with self._engine.begin() as conn:
            current = await repo.get_policy(conn, actor.tenant_id, policy_id, for_update=True)
            if current is None:
                raise NotFoundError("Policy not found.")
            now = self._clock()
            changes = {
                "name": data.name,
                "require_passing_evaluation": data.require_passing_evaluation,
                "evaluation_suite_id": data.evaluation_suite_id,
                "enabled": data.enabled,
                "revision": current.revision + 1,
                "updated_at": now,
            }
            await repo.update_policy(conn, actor.tenant_id, policy_id, changes)
            updated = await repo.get_policy(conn, actor.tenant_id, policy_id)
            assert updated is not None
            await self._audit(
                conn,
                actor.tenant_id,
                actor.audit_name,
                "policy.updated",
                "policy",
                policy_id,
                self._policy_details(updated),
            )
        return updated

    # Approvals -----------------------------------------------------------------

    async def list_approvals(
        self, tenant_id: UUID, filters: Mapping[str, Any], cursor: str | None, limit: int
    ) -> Page[Approval]:
        after = self._after(cursor, tenant_id, "approvals")
        async with self._engine.connect() as conn:
            rows = await repo.list_approvals(conn, tenant_id, filters, after, limit)
        return self._page(rows, limit, tenant_id, "approvals", lambda a: (a.requested_at, a.id))

    async def get_approval(self, tenant_id: UUID, approval_id: UUID) -> Approval:
        async with self._engine.connect() as conn:
            approval = await repo.get_approval(conn, tenant_id, approval_id)
        if approval is None:
            raise NotFoundError("Approval request not found.")
        return approval

    @staticmethod
    def _request_hash(actor: Actor, data: NewApproval) -> str:
        canonical = json.dumps(
            {
                "requested_by": str(actor.user_id),
                "agent_id": str(data.agent_id),
                "agent_version": data.agent_version,
                "action": data.action.value,
                "scope": data.scope,
                "digest": data.digest,
                "justification": data.justification,
            },
            sort_keys=True,
        )
        return hashlib.sha256(canonical.encode()).hexdigest()

    async def request_approval(
        self, actor: Actor, data: NewApproval, idempotency_key: str | None = None
    ) -> Approval:
        request_hash = self._request_hash(actor, data)
        if idempotency_key is not None:
            replay = await self._replay(actor.tenant_id, idempotency_key, request_hash)
            if replay is not None:
                return replay
        approval_id = uuid4()
        try:
            async with self._engine.begin() as conn:
                published = await repo.published_version(
                    conn, actor.tenant_id, data.agent_id, data.agent_version
                )
                if published and data.digest and published.digest != data.digest:
                    raise ValidationFailedError("digest", "does not match the published version")
                await repo.insert_approval(
                    conn,
                    {
                        "id": approval_id,
                        "tenant_id": actor.tenant_id,
                        "agent_id": data.agent_id,
                        "agent_version": data.agent_version,
                        "digest": data.digest,
                        "action": data.action.value,
                        "scope": data.scope,
                        "status": ApprovalStatus.PENDING.value,
                        "justification": data.justification,
                        "requested_by": actor.user_id,
                        "requested_at": self._clock(),
                        "idempotency_key": idempotency_key,
                        "request_hash": request_hash,
                    },
                )
                await self._audit(
                    conn,
                    actor.tenant_id,
                    actor.audit_name,
                    "approval.requested",
                    "approval",
                    approval_id,
                    {
                        "agent_id": str(data.agent_id),
                        "agent_version": data.agent_version,
                        "action": data.action.value,
                        "scope": data.scope,
                    },
                )
                created = await repo.get_approval(conn, actor.tenant_id, approval_id)
        except IntegrityError as exc:
            if _constraint(exc) == "uq_approvals_idempotency" and idempotency_key is not None:
                replay = await self._replay(actor.tenant_id, idempotency_key, request_hash)
                if replay is not None:
                    return replay
            raise ConflictError(
                "An open approval request already exists for this version, action and scope."
            ) from exc
        assert created is not None
        return created

    async def _replay(self, tenant_id: UUID, key: str, request_hash: str) -> Approval | None:
        async with self._engine.connect() as conn:
            found = await repo.approval_by_idempotency_key(conn, tenant_id, key)
        if found is None:
            return None
        approval, stored_hash = found
        if stored_hash != request_hash:
            raise ConflictError("This Idempotency-Key was used with a different request.")
        return approval

    async def decide_approval(
        self,
        actor: Actor,
        approval_id: UUID,
        decision: Literal["approved", "rejected"],
        note: str | None,
    ) -> Approval:
        blocked: tuple[Approval, Policy, EvaluationVerdict, EvaluationEvidence | None] | None = None
        async with self._engine.begin() as conn:
            approval = await repo.get_approval(conn, actor.tenant_id, approval_id, for_update=True)
            if approval is None:
                raise NotFoundError("Approval request not found.")
            if approval.requested_by == actor.user_id:
                raise ForbiddenError("Reviewers cannot decide their own approval requests.")
            if approval.status is not ApprovalStatus.PENDING:
                raise ConflictError(
                    f"Only pending requests can be decided; this one is {approval.status}."
                )
            now = self._clock()
            changes: dict[str, Any] = {
                "decided_by": actor.user_id,
                "decided_at": now,
                "decision_note": note,
            }
            if decision == "approved":
                published = await repo.published_version(
                    conn, actor.tenant_id, approval.agent_id, approval.agent_version
                )
                if published is None:
                    raise PreconditionFailedError(
                        "This agent version is not published.",
                        "agent_version",
                        "version_not_published",
                    )
                if approval.digest is not None and approval.digest != published.digest:
                    raise PreconditionFailedError(
                        "The requested digest does not match the published version.",
                        "digest",
                        "digest_mismatch",
                    )
                policy = select_policy(
                    await repo.policies_for_action(conn, actor.tenant_id, approval.action),
                    approval.action,
                    approval.scope,
                )
                evidence: EvaluationEvidence | None = None
                if policy is not None and policy.require_passing_evaluation:
                    verdict, evidence = evaluation_verdict(
                        policy,
                        await repo.evaluations_for_version(
                            conn, actor.tenant_id, approval.agent_id, approval.agent_version
                        ),
                    )
                    if verdict is not EvaluationVerdict.PASSED:
                        blocked = (approval, policy, verdict, evidence)
                if blocked is None:
                    changes |= {
                        "status": ApprovalStatus.APPROVED.value,
                        "digest": published.digest,
                        "policy_id": policy.id if policy else None,
                        "policy_revision": policy.revision if policy else None,
                    }
                    if evidence is not None:
                        changes |= {
                            "evaluation_id": evidence.evaluation_id,
                            "evaluation_suite_id": evidence.suite_id,
                            "evaluation_outcome": evidence.outcome,
                            "evaluation_passed": evidence.passed,
                            "evaluation_failed": evidence.failed,
                            "evaluation_occurred_at": evidence.occurred_at,
                        }
            else:
                changes["status"] = ApprovalStatus.REJECTED.value
            if blocked is None:
                decided = await self._finish(conn, actor, approval, changes)
        if blocked is not None:
            await self._record_block(actor, *blocked)
        return decided

    async def _finish(
        self, conn: AsyncConnection, actor: Actor, approval: Approval, changes: Mapping[str, Any]
    ) -> Approval:
        await repo.update_approval(conn, actor.tenant_id, approval.id, changes)
        decided = await repo.get_approval(conn, actor.tenant_id, approval.id)
        assert decided is not None
        details: dict[str, Any] = {
            "agent_id": str(decided.agent_id),
            "agent_version": decided.agent_version,
            "action": decided.action.value,
            "scope": decided.scope,
            "digest": decided.digest,
            "policy_id": str(decided.policy_id) if decided.policy_id else None,
            "policy_revision": decided.policy_revision,
        }
        if decided.evaluation is not None:
            details["evaluation_id"] = str(decided.evaluation.evaluation_id)
        await self._audit(
            conn,
            actor.tenant_id,
            actor.audit_name,
            f"approval.{decided.status.value}",
            "approval",
            decided.id,
            details,
        )
        await self._publish_decision(conn, decided)
        _log.info(
            "approval decided",
            extra={"fields": {"approval_id": str(decided.id), "decision": decided.status.value}},
        )
        return decided

    async def _record_block(
        self,
        actor: Actor,
        approval: Approval,
        policy: Policy,
        verdict: EvaluationVerdict,
        evidence: EvaluationEvidence | None,
    ) -> None:
        async with self._engine.begin() as conn:
            await self._audit(
                conn,
                actor.tenant_id,
                actor.audit_name,
                "approval.blocked",
                "approval",
                approval.id,
                {
                    "agent_id": str(approval.agent_id),
                    "agent_version": approval.agent_version,
                    "reason": verdict.value,
                    "policy_id": str(policy.id),
                    "policy_revision": policy.revision,
                    "evaluation_id": str(evidence.evaluation_id) if evidence else None,
                },
            )
        message = (
            "A passing evaluation of this exact version is required; none was found."
            if verdict is EvaluationVerdict.MISSING
            else "The latest evaluation of this exact version did not pass."
        )
        raise PreconditionFailedError(message, "evaluation", verdict.value)

    async def revoke_approval(self, actor: Actor, approval_id: UUID, note: str | None) -> Approval:
        async with self._engine.begin() as conn:
            approval = await repo.get_approval(conn, actor.tenant_id, approval_id, for_update=True)
            if approval is None:
                raise NotFoundError("Approval request not found.")
            if approval.status is not ApprovalStatus.APPROVED:
                raise ConflictError(
                    f"Only approved requests can be revoked; this one is {approval.status}."
                )
            changes = {
                "status": ApprovalStatus.REVOKED.value,
                "decided_by": actor.user_id,
                "decided_at": self._clock(),
                "decision_note": note,
            }
            return await self._finish(conn, actor, approval, changes)

    # Audit ---------------------------------------------------------------------

    async def list_audit(
        self, tenant_id: UUID, resource_id: UUID | None, cursor: str | None, limit: int
    ) -> Page[AuditEntry]:
        after = self._after(cursor, tenant_id, "audit")
        async with self._engine.connect() as conn:
            rows = await repo.list_audit(conn, tenant_id, resource_id, after, limit)
        entries = [
            AuditEntry(
                row.id,
                row.tenant_id,
                row.occurred_at,
                row.actor,
                row.action,
                row.resource_type,
                row.resource_id,
                row.details,
                row.correlation_id,
            )
            for row in rows
        ]
        return self._page(entries, limit, tenant_id, "audit", lambda e: (e.occurred_at, e.id))

    # Request-path decision -------------------------------------------------------

    async def check(self, query: DecisionQuery) -> Decision:
        required = query.action in await self.required_actions(query.tenant_id)
        if not required:
            return decide(
                query,
                required=False,
                licensed=False,
                held=None,
                approvals=[],
                policies=[],
                evaluations=[],
            )
        try:
            licensed = await self._license.active(query.tenant_id)
        except PortUnavailableError as exc:
            raise DependencyUnavailableError("Licensing") from exc
        if not licensed:
            return decide(
                query,
                required=True,
                licensed=False,
                held=None,
                approvals=[],
                policies=[],
                evaluations=[],
            )
        async with self._engine.connect() as conn:
            policies = await repo.policies_for_action(conn, query.tenant_id, query.action)
            held = (
                await repo.get_approval(conn, query.tenant_id, query.approval_id)
                if query.approval_id
                else None
            )
            approvals = await repo.approvals_for_version(
                conn, query.tenant_id, query.agent_id, query.agent_version, query.action
            )
            evaluations = await repo.evaluations_for_version(
                conn, query.tenant_id, query.agent_id, query.agent_version
            )
        return decide(
            query,
            required=True,
            licensed=True,
            held=held,
            approvals=approvals,
            policies=policies,
            evaluations=evaluations,
        )

    # Event consumers ---------------------------------------------------------------

    async def on_version_published(self, envelope: EventEnvelope) -> None:
        consumer = "governance__agent_version_published_v1"
        try:
            data = _VersionPublished.model_validate(envelope.data)
        except ValidationError:
            _log.warning("ignoring invalid event", extra={"fields": {"event_id": str(envelope.id)}})
            return
        async with self._engine.begin() as conn:
            if not await claim(conn, event_inbox, envelope, consumer):
                return
            await repo.record_published_version(
                conn,
                {
                    "tenant_id": envelope.tenant_id,
                    "agent_id": data.agent_id,
                    "version": data.version,
                    "digest": data.digest,
                    "kind": data.kind,
                    "published_by": data.published_by,
                    "published_at": envelope.occurred_at,
                },
            )

    async def on_evaluation_completed(self, envelope: EventEnvelope) -> None:
        consumer = "governance__evaluation_completed_v1"
        try:
            data = _EvaluationCompleted.model_validate(envelope.data)
        except ValidationError:
            _log.warning("ignoring invalid event", extra={"fields": {"event_id": str(envelope.id)}})
            return
        async with self._engine.begin() as conn:
            if not await claim(conn, event_inbox, envelope, consumer):
                return
            await repo.record_evaluation(
                conn,
                {
                    "tenant_id": envelope.tenant_id,
                    "evaluation_id": data.evaluation_id,
                    "agent_id": data.agent_id,
                    "agent_version": data.agent_version,
                    "suite_id": data.suite_id,
                    "outcome": data.outcome,
                    "passed": data.passed,
                    "failed": data.failed,
                    "occurred_at": envelope.occurred_at,
                },
            )
