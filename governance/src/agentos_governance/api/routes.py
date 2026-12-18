from datetime import UTC, datetime
from typing import Annotated
from uuid import UUID

from agentos_auth import Auth, Principal
from fastapi import APIRouter, Depends, Header, Query

from agentos_governance.api.schemas import (
    ApprovalIn,
    ApprovalOut,
    ApprovalPage,
    AuditOut,
    AuditPage,
    DecisionIn,
    DecisionOut,
    DecisionQueryIn,
    PolicyIn,
    PolicyOut,
    PolicyPage,
    PolicyUpdateIn,
    RequirementsOut,
    RevocationIn,
)
from agentos_governance.application.service import (
    Actor,
    GovernanceService,
    NewApproval,
    NewPolicy,
    PolicyChanges,
)
from agentos_governance.domain.model import ApprovalStatus, DecisionQuery, GovernedAction

DECISION_CALLERS = frozenset({"runtime", "distribution", "marketplace", "registry"})
Cursor = Annotated[str | None, Query(max_length=512)]
Limit = Annotated[int, Query(ge=1, le=100)]


def _tenant(principal: Principal) -> UUID:
    assert principal.tenant_id is not None
    return principal.tenant_id


def _actor(principal: Principal) -> Actor:
    return Actor(tenant_id=_tenant(principal), user_id=principal.user_id)


def public_router(auth: Auth, service: GovernanceService) -> APIRouter:
    router = APIRouter(prefix="/api/v1/governance")
    read_policies = Depends(auth.require("governance.policy.read"))
    write_policies = Depends(auth.require("governance.policy.write"))
    read_approvals = Depends(auth.require("governance.approval.read"))
    request_approval = Depends(auth.require("governance.approval.request"))
    decide = Depends(auth.require("governance.approval.decide"))
    read_audit = Depends(auth.require("governance.audit.read"))

    @router.get("/requirements", tags=["policies"])
    async def get_requirements(principal: Principal = read_policies) -> RequirementsOut:
        actions = await service.required_actions(_tenant(principal))
        return RequirementsOut(
            tenant_id=_tenant(principal),
            required_actions=sorted(actions),
            source="static" if service.requirements_source == "static" else "identity",
        )

    @router.get("/policies", tags=["policies"])
    async def list_policies(
        cursor: Cursor = None, limit: Limit = 50, principal: Principal = read_policies
    ) -> PolicyPage:
        page = await service.list_policies(_tenant(principal), cursor, limit)
        return PolicyPage(items=[PolicyOut.of(p) for p in page.items], next_cursor=page.next_cursor)

    @router.post("/policies", status_code=201, tags=["policies"])
    async def create_policy(body: PolicyIn, principal: Principal = write_policies) -> PolicyOut:
        policy = await service.create_policy(_actor(principal), NewPolicy(**body.model_dump()))
        return PolicyOut.of(policy)

    @router.get("/policies/{policy_id}", tags=["policies"])
    async def get_policy(policy_id: UUID, principal: Principal = read_policies) -> PolicyOut:
        return PolicyOut.of(await service.get_policy(_tenant(principal), policy_id))

    @router.put("/policies/{policy_id}", tags=["policies"])
    async def update_policy(
        policy_id: UUID, body: PolicyUpdateIn, principal: Principal = write_policies
    ) -> PolicyOut:
        policy = await service.update_policy(
            _actor(principal), policy_id, PolicyChanges(**body.model_dump())
        )
        return PolicyOut.of(policy)

    @router.get("/approvals", tags=["approvals"])
    async def list_approvals(
        agent_id: UUID | None = None,
        agent_version: Annotated[int | None, Query(ge=1)] = None,
        status: ApprovalStatus | None = None,
        action: GovernedAction | None = None,
        cursor: Cursor = None,
        limit: Limit = 50,
        principal: Principal = read_approvals,
    ) -> ApprovalPage:
        filters = {
            "agent_id": agent_id,
            "agent_version": agent_version,
            "status": status.value if status else None,
            "action": action.value if action else None,
        }
        page = await service.list_approvals(_tenant(principal), filters, cursor, limit)
        return ApprovalPage(
            items=[ApprovalOut.of(a) for a in page.items], next_cursor=page.next_cursor
        )

    @router.post("/approvals", status_code=201, tags=["approvals"])
    async def create_approval(
        body: ApprovalIn,
        idempotency_key: Annotated[
            str | None, Header(alias="Idempotency-Key", min_length=8, max_length=100)
        ] = None,
        principal: Principal = request_approval,
    ) -> ApprovalOut:
        approval = await service.request_approval(
            _actor(principal), NewApproval(**body.model_dump()), idempotency_key
        )
        return ApprovalOut.of(approval)

    @router.get("/approvals/{approval_id}", tags=["approvals"])
    async def get_approval(approval_id: UUID, principal: Principal = read_approvals) -> ApprovalOut:
        return ApprovalOut.of(await service.get_approval(_tenant(principal), approval_id))

    @router.post("/approvals/{approval_id}/decision", tags=["approvals"])
    async def decide_approval(
        approval_id: UUID, body: DecisionIn, principal: Principal = decide
    ) -> ApprovalOut:
        approval = await service.decide_approval(
            _actor(principal), approval_id, body.decision, body.note
        )
        return ApprovalOut.of(approval)

    @router.post("/approvals/{approval_id}/revocation", tags=["approvals"])
    async def revoke_approval(
        approval_id: UUID, body: RevocationIn, principal: Principal = decide
    ) -> ApprovalOut:
        return ApprovalOut.of(
            await service.revoke_approval(_actor(principal), approval_id, body.note)
        )

    @router.get("/audit", tags=["audit"])
    async def list_audit(
        resource_id: UUID | None = None,
        cursor: Cursor = None,
        limit: Limit = 50,
        principal: Principal = read_audit,
    ) -> AuditPage:
        page = await service.list_audit(_tenant(principal), resource_id, cursor, limit)
        return AuditPage(items=[AuditOut.of(e) for e in page.items], next_cursor=page.next_cursor)

    return router


def internal_router(auth: Auth, service: GovernanceService) -> APIRouter:
    router = APIRouter(prefix="/internal/v1")
    caller = Depends(auth.require_service(DECISION_CALLERS))

    @router.post("/decisions", tags=["internal"])
    async def check_decision(body: DecisionQueryIn, _: Principal = caller) -> DecisionOut:
        decision = await service.check(DecisionQuery(**body.model_dump()))
        return DecisionOut.of(decision, datetime.now(UTC))

    return router
