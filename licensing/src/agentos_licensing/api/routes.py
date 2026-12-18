from typing import Annotated, Any, cast
from uuid import UUID

from agentos_auth import Auth, Principal
from agentos_service_kit import ApiError
from fastapi import APIRouter, Depends, Path, Query, Request

from agentos_licensing.adapters.catalog import Catalog
from agentos_licensing.api.schemas import (
    AuditOut,
    AuditPage,
    EntitlementDecisionOut,
    EntitlementName,
    ErrorOut,
    GrantCreate,
    GrantOut,
    GrantPage,
    GrantUpdate,
    ModuleOut,
    PlanBody,
    PlanCreate,
    PlanOut,
    PlanRef,
    Reactivation,
    StatusChange,
    TenantDecisionsOut,
    TenantLicenseOut,
    TenantModuleOut,
)
from agentos_licensing.application.service import (
    EntitlementView,
    GrantChanges,
    GrantDraft,
    LicensingService,
    PlanDraft,
)
from agentos_licensing.domain.models import (
    Grant,
    InvalidLicenseError,
    Limits,
    Plan,
    parse_limits,
    render_limits,
)

Cursor = Annotated[str | None, Query(max_length=512, description="Opaque cursor from next_cursor.")]
Limit = Annotated[int, Query(ge=1, le=200)]
EntitlementPath = Annotated[EntitlementName, Path()]


def errors(*statuses: int) -> dict[int | str, dict[str, Any]]:
    return {status: {"model": ErrorOut} for status in statuses}


def get_service(request: Request) -> LicensingService:
    return cast(LicensingService, request.app.state.service)


ServiceDep = Annotated[LicensingService, Depends(get_service)]


def actor(principal: Principal) -> str:
    return f"user:{principal.subject}"


def limits(raw: dict[str, str | int], field: str = "limits") -> Limits:
    try:
        return parse_limits(raw)
    except InvalidLicenseError as exc:
        raise ApiError(
            422,
            "validation_failed",
            "The request is invalid.",
            details=[{"field": field, "issue": str(exc)}],
        ) from None


def plan_out(plan: Plan) -> PlanOut:
    return PlanOut(
        id=plan.id,
        name=plan.name,
        description=plan.description,
        entitlements=list(plan.entitlements),
        limits=render_limits(plan.limits),
        created_at=plan.created_at,
        updated_at=plan.updated_at,
    )


def grant_out(grant: Grant, service: LicensingService) -> GrantOut:
    return GrantOut(
        id=grant.id,
        tenant_id=grant.tenant_id,
        entitlement=grant.entitlement,
        plan_id=grant.plan_id,
        status=service.effective_status(grant),
        valid_from=grant.valid_from,
        valid_until=grant.valid_until,
        limits=render_limits(grant.limits),
        reason=grant.reason,
        created_at=grant.created_at,
        updated_at=grant.updated_at,
        created_by=grant.created_by,
        updated_by=grant.updated_by,
    )


def decision_out(view: EntitlementView) -> EntitlementDecisionOut:
    return EntitlementDecisionOut(
        status=view.status, valid_until=view.valid_until, limits=render_limits(view.limits)
    )


def _plan_draft(body: PlanBody) -> PlanDraft:
    return PlanDraft(
        name=body.name,
        description=body.description,
        entitlements=tuple(body.entitlements),
        limits=limits(body.limits),
    )


def build_router(auth: Auth, catalog: Catalog) -> APIRouter:
    router = APIRouter()
    tenant_read = auth.require("licensing.tenant.read")
    grants_read = auth.require("licensing.grants.read")
    grants_manage = auth.require("licensing.grants.manage")
    plans_manage = auth.require("licensing.plans.manage")
    audit_read = auth.require("licensing.audit.read")

    InternalDep = Annotated[Principal, Depends(auth.require_service(catalog.service_ids))]

    @router.get(
        "/api/v1/licensing/tenant",
        operation_id="getTenantLicenses",
        response_model=TenantLicenseOut,
        tags=["tenant"],
        responses=errors(401, 403),
        summary="The active tenant's module licenses (tenant admins, read-only)",
    )
    async def tenant_licenses(
        service: ServiceDep, principal: Annotated[Principal, Depends(tenant_read)]
    ) -> TenantLicenseOut:
        tenant_id = principal.tenant_id
        if tenant_id is None:
            raise ApiError(403, "forbidden", "Select a workspace first.")
        views = await service.tenant_view(tenant_id)
        return TenantLicenseOut(
            tenant_id=tenant_id,
            modules=[
                TenantModuleOut(
                    entitlement=view.entitlement,
                    name=view.name,
                    status=view.status,
                    valid_from=view.valid_from,
                    valid_until=view.valid_until,
                    limits=render_limits(view.limits),
                    plan=PlanRef(id=view.plan.id, name=view.plan.name) if view.plan else None,
                )
                for view in views
            ],
        )

    @router.get(
        "/api/v1/licensing/modules",
        operation_id="listLicensableModules",
        response_model=list[ModuleOut],
        tags=["operator"],
        responses=errors(401, 403),
        summary="Licensable modules from the module catalog",
    )
    async def licensable_modules(
        service: ServiceDep, _: Annotated[Principal, Depends(grants_read)]
    ) -> list[ModuleOut]:
        return [
            ModuleOut(
                id=module.id,
                name=module.name,
                entitlement=module.entitlement,
                description=module.description,
            )
            for module in service.modules()
        ]

    @router.get(
        "/api/v1/licensing/plans",
        operation_id="listPlans",
        response_model=list[PlanOut],
        tags=["operator"],
        responses=errors(401, 403),
    )
    async def list_plans(
        service: ServiceDep, _: Annotated[Principal, Depends(grants_read)]
    ) -> list[PlanOut]:
        return [plan_out(plan) for plan in await service.plans()]

    @router.post(
        "/api/v1/licensing/plans",
        operation_id="createPlan",
        response_model=PlanOut,
        status_code=201,
        tags=["operator"],
        responses=errors(401, 403, 409, 422),
    )
    async def create_plan(
        body: PlanCreate,
        service: ServiceDep,
        principal: Annotated[Principal, Depends(plans_manage)],
    ) -> PlanOut:
        return plan_out(await service.create_plan(actor(principal), body.id, _plan_draft(body)))

    @router.put(
        "/api/v1/licensing/plans/{plan_id}",
        operation_id="updatePlan",
        response_model=PlanOut,
        tags=["operator"],
        responses=errors(401, 403, 404, 422),
    )
    async def update_plan(
        plan_id: Annotated[str, Path(max_length=63)],
        body: PlanBody,
        service: ServiceDep,
        principal: Annotated[Principal, Depends(plans_manage)],
    ) -> PlanOut:
        return plan_out(await service.update_plan(actor(principal), plan_id, _plan_draft(body)))

    @router.get(
        "/api/v1/licensing/grants",
        operation_id="listGrants",
        response_model=GrantPage,
        tags=["operator"],
        responses=errors(400, 401, 403),
    )
    async def list_grants(
        service: ServiceDep,
        _: Annotated[Principal, Depends(grants_read)],
        tenant_id: UUID | None = None,
        cursor: Cursor = None,
        limit: Limit = 50,
    ) -> GrantPage:
        page = await service.grants(tenant_id, cursor, limit)
        return GrantPage(
            items=[grant_out(grant, service) for grant in page.items],
            next_cursor=page.next_cursor,
        )

    @router.post(
        "/api/v1/licensing/grants",
        operation_id="createGrant",
        response_model=GrantOut,
        status_code=201,
        tags=["operator"],
        responses=errors(401, 403, 409, 422),
    )
    async def create_grant(
        body: GrantCreate,
        service: ServiceDep,
        principal: Annotated[Principal, Depends(grants_manage)],
    ) -> GrantOut:
        grant = await service.create_grant(
            actor(principal),
            GrantDraft(
                tenant_id=body.tenant_id,
                entitlement=body.module,
                plan_id=body.plan_id,
                valid_from=body.valid_from,
                valid_until=body.valid_until,
                limits=limits(body.limits),
                reason=body.reason,
            ),
        )
        return grant_out(grant, service)

    @router.get(
        "/api/v1/licensing/grants/{grant_id}",
        operation_id="getGrant",
        response_model=GrantOut,
        tags=["operator"],
        responses=errors(401, 403, 404),
    )
    async def get_grant(
        grant_id: UUID, service: ServiceDep, _: Annotated[Principal, Depends(grants_read)]
    ) -> GrantOut:
        return grant_out(await service.grant(grant_id), service)

    @router.patch(
        "/api/v1/licensing/grants/{grant_id}",
        operation_id="updateGrant",
        response_model=GrantOut,
        tags=["operator"],
        responses=errors(401, 403, 404, 409, 422),
        summary="Change validity, limits or plan of an active or pending grant",
    )
    async def update_grant(
        grant_id: UUID,
        body: GrantUpdate,
        service: ServiceDep,
        principal: Annotated[Principal, Depends(grants_manage)],
    ) -> GrantOut:
        changes = GrantChanges(
            provided=frozenset(body.model_fields_set),
            plan_id=body.plan_id,
            valid_from=body.valid_from,
            valid_until=body.valid_until,
            limits=limits(body.limits) if body.limits is not None else {},
            reason=body.reason,
        )
        return grant_out(await service.update_grant(actor(principal), grant_id, changes), service)

    @router.post(
        "/api/v1/licensing/grants/{grant_id}/suspend",
        operation_id="suspendGrant",
        response_model=GrantOut,
        tags=["operator"],
        responses=errors(401, 403, 404, 409),
    )
    async def suspend_grant(
        grant_id: UUID,
        service: ServiceDep,
        principal: Annotated[Principal, Depends(grants_manage)],
        body: StatusChange | None = None,
    ) -> GrantOut:
        grant = await service.change_status(
            actor(principal), grant_id, "suspend", body.reason if body else None
        )
        return grant_out(grant, service)

    @router.post(
        "/api/v1/licensing/grants/{grant_id}/revoke",
        operation_id="revokeGrant",
        response_model=GrantOut,
        tags=["operator"],
        responses=errors(401, 403, 404, 409),
    )
    async def revoke_grant(
        grant_id: UUID,
        service: ServiceDep,
        principal: Annotated[Principal, Depends(grants_manage)],
        body: StatusChange | None = None,
    ) -> GrantOut:
        grant = await service.change_status(
            actor(principal), grant_id, "revoke", body.reason if body else None
        )
        return grant_out(grant, service)

    @router.post(
        "/api/v1/licensing/grants/{grant_id}/reactivate",
        operation_id="reactivateGrant",
        response_model=GrantOut,
        tags=["operator"],
        responses=errors(401, 403, 404, 409, 422),
    )
    async def reactivate_grant(
        grant_id: UUID,
        body: Reactivation,
        service: ServiceDep,
        principal: Annotated[Principal, Depends(grants_manage)],
    ) -> GrantOut:
        grant = await service.change_status(
            actor(principal), grant_id, "reactivate", body.reason, body.valid_until
        )
        return grant_out(grant, service)

    @router.get(
        "/api/v1/licensing/audit",
        operation_id="listGrantAudit",
        response_model=AuditPage,
        tags=["operator"],
        responses=errors(400, 401, 403),
        summary="Append-only license audit, newest first",
    )
    async def audit(
        service: ServiceDep,
        _: Annotated[Principal, Depends(audit_read)],
        tenant_id: UUID | None = None,
        grant_id: UUID | None = None,
        cursor: Cursor = None,
        limit: Limit = 50,
    ) -> AuditPage:
        page = await service.audit(tenant_id, grant_id, cursor, limit)
        return AuditPage(
            items=[
                AuditOut(
                    id=entry.id,
                    occurred_at=entry.occurred_at,
                    actor=entry.actor,
                    action=entry.action,
                    tenant_id=entry.tenant_id,
                    grant_id=entry.grant_id,
                    plan_id=entry.plan_id,
                    entitlement=entry.entitlement,
                    from_status=entry.from_status,
                    to_status=entry.to_status,
                    reason=entry.reason,
                    details=entry.details,
                )
                for entry in page.items
            ],
            next_cursor=page.next_cursor,
        )

    @router.get(
        "/internal/v1/entitlements/{tenant_id}/{entitlement}",
        operation_id="getEntitlementDecision",
        response_model=EntitlementDecisionOut,
        tags=["internal"],
        responses=errors(401, 403, 422),
        summary="Entitlement decision for one tenant and module (service tokens only)",
    )
    async def entitlement_decision(
        tenant_id: UUID,
        entitlement: EntitlementPath,
        service: ServiceDep,
        _: InternalDep,
    ) -> EntitlementDecisionOut:
        return decision_out(await service.decision(tenant_id, entitlement))

    @router.get(
        "/internal/v1/entitlements/{tenant_id}",
        operation_id="getTenantEntitlements",
        response_model=TenantDecisionsOut,
        tags=["internal"],
        responses=errors(401, 403),
        summary="Entitlement decisions for every licensable module of one tenant",
    )
    async def tenant_decisions(
        tenant_id: UUID, service: ServiceDep, _: InternalDep
    ) -> TenantDecisionsOut:
        views = await service.tenant_view(tenant_id)
        return TenantDecisionsOut(
            tenant_id=tenant_id,
            entitlements={view.entitlement: decision_out(view) for view in views},
        )

    return router
